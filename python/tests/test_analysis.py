"""Plane polars T1-T8 defined in Python (#5), checked against FlyingWingFlaps (C++) and against each other."""

import math
import warnings

import numpy as np
import pytest
from test_geometry import build_flying_wing
from test_plane_run import (
    ELEVON_ANGLES,
    FLYING_WING_ALPHAS,
    FLYING_WING_REFERENCE_DECIMALS,
    MAX_THREADS,
    REFERENCE,
    ROUNDING_EPSILON,
    make_flying_wing,
    read_csv,
)

import flow5
from flow5.analysis import FlapKey, PlanePolarSpec

T1_VELOCITY = 15.0  # m/s, as in FlyingWingFlaps
GRAVITY = 9.81  # m/s2, the core's value in the balance speed
LEFT, RIGHT = "Main wing_flap_1", "Main wing_flap_2"
PITCH = flow5.Mix("pitch", {LEFT: 1.0, RIGHT: 1.0})
ROLL = flow5.Mix("roll", {LEFT: 1.0, RIGHT: -1.0})
TRIM_ANGLES = [-6.0, -5.0, -4.0, -3.0, -2.0, -1.0, 0.0]
CROSS_TOLERANCE = 1e-9  # inviscid coefficients do not depend on the velocity
CONSISTENCY_TOLERANCE = 1e-6
TRIM_BALANCE_TOLERANCE = 5e-3
VLM_LIFT_SLOPE_TOLERANCE = 0.05
OTF_VISCOUS_TOLERANCE = 1e-3  # same deflection, alpha and speed; T7 trims in its own iteration


def printed_tolerance(text: str) -> float:
    """Half a unit of the last printed decimal of a fixed-point value."""
    decimals = len(text.split(".")[1]) if "." in text else 0
    return 0.5 * 10.0**-decimals + ROUNDING_EPSILON


@pytest.fixture
def plane() -> flow5.Plane:
    make_flying_wing()  # creates the foils; the plane itself is built in Python
    return build_flying_wing()


def symmetric(delta: float) -> dict[FlapKey, float]:
    return {LEFT: delta, RIGHT: delta}


def test_t1_polar_without_xml_reproduces_cpp_sweep(plane: flow5.Plane) -> None:
    reference = {(float(r["delta"]), float(r["alpha"])): r for r in read_csv(REFERENCE / "flying_wing_elevons_t1.csv")}
    tolerance = 0.5 * 10.0**-FLYING_WING_REFERENCE_DECIMALS + ROUNDING_EPSILON

    for delta in ELEVON_ANGLES:
        spec = flow5.FixedSpeedPolar(velocity=T1_VELOCITY, flaps=symmetric(delta))
        polar = flow5.create_polar(plane, spec, name=f"T1 {delta:+g}")
        results = flow5.run(plane, polar, FLYING_WING_ALPHAS, max_threads=MAX_THREADS)

        np.testing.assert_array_equal(results.table["alpha"], FLYING_WING_ALPHAS)
        for opp in results.points:
            row = reference[(delta, opp.alpha)]
            assert opp.cl == pytest.approx(float(row["CL"]), abs=tolerance)
            assert opp.cm == pytest.approx(float(row["Cm"]), abs=tolerance)
            assert opp.flap_moments[0] == pytest.approx([float(row["HM_left"]), float(row["HM_right"])], abs=tolerance)


def test_t7_trim_and_control_derivatives_reproduce_cpp(plane: flow5.Plane) -> None:
    spec = flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH, ROLL])
    polar = flow5.create_polar(plane, spec, name="T7 elevons")
    results = flow5.run(plane, polar, TRIM_ANGLES, max_threads=MAX_THREADS)

    reference = read_csv(REFERENCE / "flying_wing_t7.csv")
    assert [opp.ctrl for opp in results.points] == TRIM_ANGLES
    for opp, row in zip(results.points, reference, strict=True):
        stability = opp.stability
        assert stability is not None
        assert stability.control_names == ["pitch", "roll"]
        pitch, roll = stability.control_derivatives
        expected = {
            "alpha": opp.alpha,
            "velocity": opp.velocity,
            "CL": opp.cl,
            "Mde_pitch": pitch["Mde"],
            "Lde_pitch": pitch["Lde"],
            "Mde_roll": roll["Mde"],
            "Lde_roll": roll["Lde"],
        }
        for column, value in expected.items():
            assert value == pytest.approx(float(row[column]), abs=printed_tolerance(row[column])), column


def test_t7_trimmed_point_is_balanced(plane: flow5.Plane) -> None:
    polar = flow5.create_polar(plane, flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH]), name="T7")
    opp = flow5.run(plane, polar, [-3.0]).points[0]
    stability = opp.stability
    assert stability is not None

    assert opp.cm == pytest.approx(0.0, abs=1e-6)
    lift = 0.5 * 1.225 * opp.velocity**2 * plane.projected_area * opp.cl
    # the core derives V_trim from its own trim force balance (P3Analysis::computeTrimmedConditions),
    # not exactly from CL q S = m g
    assert lift == pytest.approx(plane.total_mass * GRAVITY, rel=TRIM_BALANCE_TOLERANCE)
    assert len(stability.eigenvalues) == 8
    assert np.shape(stability.a_long) == (4, 4)
    assert len(stability.b_long) == 1
    assert stability.derivatives["Cma"] < 0.0  # statically stable
    assert stability.neutral_point_x > plane.cog[0]


def test_t2_velocity_balances_weight(plane: flow5.Plane) -> None:
    polar = flow5.create_polar(plane, flow5.FixedLiftPolar(flaps=symmetric(-3.0)), name="T2")
    for opp in flow5.run(plane, polar, [4.0, 6.0]).points:
        lift = 0.5 * 1.225 * opp.velocity**2 * plane.projected_area * opp.cl
        assert lift == pytest.approx(plane.total_mass * GRAVITY, rel=1e-4)


def test_t4_and_t8_match_t1_at_the_same_alpha(plane: flow5.Plane) -> None:
    flaps = symmetric(-3.0)
    t1 = flow5.run(plane, flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0, flaps=flaps), "T1"), [4.0])
    t4 = flow5.run(plane, flow5.create_polar(plane, flow5.FixedAlphaPolar(alpha=4.0, flaps=flaps), "T4"), [10.0, 20.0])
    t8_polar = flow5.create_polar(plane, flow5.OperatingPointsPolar(flaps=flaps), "T8")
    t8 = flow5.run_points(plane, t8_polar, [(4.0, 0.0, 10.0), (4.0, 0.0, 20.0)])

    expected = t1.points[0]
    for opp in (*t4.points, *t8.points):
        assert opp.alpha == pytest.approx(4.0)
        assert opp.cl == pytest.approx(expected.cl, abs=CROSS_TOLERANCE)
        assert opp.cm == pytest.approx(expected.cm, abs=CROSS_TOLERANCE)
    np.testing.assert_allclose(t4.table["velocity"], [10.0, 20.0])


def test_t5_sideslip_is_antisymmetric(plane: flow5.Plane) -> None:
    polar = flow5.create_polar(plane, flow5.SideslipPolar(alpha=4.0, velocity=10.0), "T5")
    table = flow5.run(plane, polar, [-5.0, 0.0, 5.0]).table

    np.testing.assert_allclose(table["beta"], [-5.0, 0.0, 5.0])
    assert table["cy"][1] == pytest.approx(0.0, abs=CONSISTENCY_TOLERANCE)
    assert table["cy"][0] == pytest.approx(-table["cy"][2], rel=1e-3)
    assert table["cn"][0] == pytest.approx(-table["cn"][2], rel=1e-3)
    assert table["cl"][0] == pytest.approx(table["cl"][2], rel=1e-6)


def test_t6_flap_range_ends_match_t1(plane: flow5.Plane) -> None:
    spec = flow5.ControlPolar(velocity=(10.0, 10.0), flaps={LEFT: (0.0, -4.0), RIGHT: (0.0, -4.0)})
    t6 = flow5.run(plane, flow5.create_polar(plane, spec, "T6"), [0.0, 1.0]).points
    for opp, delta in zip(t6, (0.0, -4.0), strict=True):
        t1_spec = flow5.FixedSpeedPolar(velocity=10.0, flaps=symmetric(delta))
        t1 = flow5.run(plane, flow5.create_polar(plane, t1_spec, f"T1 {delta}"), [0.0]).points[0]
        assert opp.cl == pytest.approx(t1.cl, abs=CONSISTENCY_TOLERANCE)
        assert opp.cm == pytest.approx(t1.cm, abs=CONSISTENCY_TOLERANCE)


def test_t6_alpha_range_is_interpolated(plane: flow5.Plane) -> None:
    spec = flow5.ControlPolar(velocity=(8.0, 12.0), alpha=(2.0, 6.0))
    table = flow5.run(plane, flow5.create_polar(plane, spec, "T6 alpha"), [0.0, 0.5, 1.0]).table

    np.testing.assert_allclose(table["alpha"], [2.0, 4.0, 6.0])
    np.testing.assert_allclose(table["velocity"], [8.0, 10.0, 12.0])
    assert np.all(np.diff(table["cl"]) > 0.0)


def test_vlm_lift_slope_is_close_to_the_panel_method(plane: flow5.Plane) -> None:
    alphas = [2.0, 6.0]
    slopes = {}
    for method in (flow5.AnalysisMethod.TRIUNIFORM, flow5.AnalysisMethod.VLM2):
        polar = flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0, method=method), method)
        cl = flow5.run(plane, polar, alphas).table["cl"]
        slopes[method] = (cl[1] - cl[0]) / (alphas[1] - alphas[0])

    assert slopes["vlm2"] == pytest.approx(slopes["triuniform"], rel=VLM_LIFT_SLOPE_TOLERANCE)


def test_span_distribution_integrates_to_the_lift(plane: flow5.Plane) -> None:
    polar = flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0), "span")
    opp = flow5.run(plane, polar, [4.0]).points[0]
    span = opp.span[0]

    assert set(span) >= {"y", "chord", "cl", "cd_induced", "bending_moment"}
    strips = span["cl"] * span["chord"]
    # strips are of equal width per panel; the chord-weighted mean cl equals the wing CL to a few %
    assert float(np.sum(strips) / np.sum(span["chord"])) == pytest.approx(opp.cl, rel=0.05)
    assert span["y"][0] < 0.0 < span["y"][-1]


def test_flap_keys_by_name_and_index(plane: flow5.Plane) -> None:
    by_name = flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0, flaps={LEFT: 2.0}), "name")
    by_index = flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0, flaps={(0, 0): 2.0}), "index")

    assert by_name.flap_angles(0) == by_index.flap_angles(0) == [2.0, 0.0]
    with pytest.raises(ValueError, match="unknown flap 'Elevon'"):
        flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0, flaps={"Elevon": 2.0}), "bad")


def test_polar_validation(plane: flow5.Plane) -> None:
    with pytest.raises(ValueError, match="thin surfaces"):
        flow5.create_polar(
            plane, flow5.FixedSpeedPolar(velocity=10.0, method=flow5.AnalysisMethod.VLM1, thin_surfaces=False), "a"
        )
    with pytest.raises(ValueError, match="velocity"):
        flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=-1.0), "b")
    with pytest.raises(ValueError, match="reference_dimensions"):
        flow5.FixedSpeedPolar(velocity=10.0, reference=flow5.ReferenceDimensions.CUSTOM)
    with pytest.raises(ValueError, match="unknown wing"):
        flow5.create_polar(plane, flow5.ControlPolar(velocity=(10.0, 10.0), tilt={"Fin": (0.0, 1.0)}), "c")
    with pytest.raises(TypeError, match="polar types"):
        flow5.create_polar(plane, PlanePolarSpec(), "d")
    polar = flow5.create_polar(plane, flow5.FixedAlphaPolar(alpha=4.0), "T4")
    with pytest.raises(ValueError, match="velocities must be > 0"):
        flow5.run(plane, polar, [0.0])
    with pytest.raises(ValueError, match="run_plane_points"):
        flow5.run(plane, flow5.create_polar(plane, flow5.OperatingPointsPolar(), "T8"), [1.0])


def test_interpolated_viscous_drag_with_flaps_warns(plane: flow5.Plane) -> None:
    spec = flow5.FixedSpeedPolar(velocity=10.0, flaps={LEFT: 2.0}, viscous_drag=flow5.ViscousDrag.INTERPOLATED)
    with pytest.warns(UserWarning, match="ignores flap deflections"):
        flow5.create_polar(plane, spec, "viscous")


@pytest.mark.parametrize(
    "spec",
    [
        flow5.ControlPolar(velocity=(10.0, 10.0), flaps={LEFT: (0.0, -4.0)}, viscous_drag=flow5.ViscousDrag.ON_THE_FLY),
        flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH], viscous_drag=flow5.ViscousDrag.ON_THE_FLY),
    ],
    ids=["T6", "T7"],
)
def test_on_the_fly_viscous_drag_with_flaps_does_not_warn_for_t6_and_t7(
    plane: flow5.Plane, spec: flow5.ControlPolar | flow5.StabilityPolar
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        flow5.create_polar(plane, spec, "viscous")


def test_on_the_fly_viscous_drag_with_fixed_flaps_does_not_warn(plane: flow5.Plane) -> None:
    spec = flow5.FixedSpeedPolar(velocity=10.0, flaps={LEFT: 2.0}, viscous_drag=flow5.ViscousDrag.ON_THE_FLY)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        flow5.create_polar(plane, spec, "viscous")


def on_the_fly_t1(plane: flow5.Plane, velocity: float, alpha: float, delta: float) -> flow5.PlaneOpp:
    """Single T1 point with symmetric elevons and on-the-fly viscous drag."""
    spec = flow5.FixedSpeedPolar(velocity=velocity, flaps=symmetric(delta), viscous_drag=flow5.ViscousDrag.ON_THE_FLY)
    return flow5.run(plane, flow5.create_polar(plane, spec, f"T1 OTF {delta:+g}"), [alpha]).points[0]


def test_t6_on_the_fly_viscous_drag_uses_the_flap_angles_of_the_range(plane: flow5.Plane) -> None:
    delta = -4.0
    spec = flow5.ControlPolar(
        velocity=(10.0, 10.0),
        flaps={LEFT: (0.0, delta), RIGHT: (0.0, delta)},
        viscous_drag=flow5.ViscousDrag.ON_THE_FLY,
    )
    t6 = flow5.run(plane, flow5.create_polar(plane, spec, "T6 OTF"), [1.0]).points[0]

    t1 = on_the_fly_t1(plane, 10.0, 0.0, delta)
    assert t6.cl == pytest.approx(t1.cl, abs=CONSISTENCY_TOLERANCE)
    assert t6.cd_viscous == pytest.approx(t1.cd_viscous, rel=OTF_VISCOUS_TOLERANCE)


def test_t7_on_the_fly_viscous_drag_uses_gain_times_control(plane: flow5.Plane) -> None:
    control = -3.0
    spec = flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH], viscous_drag=flow5.ViscousDrag.ON_THE_FLY)
    t7 = flow5.run(plane, flow5.create_polar(plane, spec, "T7 OTF"), [control]).points[0]

    t1 = on_the_fly_t1(plane, t7.velocity, t7.alpha, control)
    assert t7.cl == pytest.approx(t1.cl, rel=OTF_VISCOUS_TOLERANCE)
    assert t7.cd_viscous == pytest.approx(t1.cd_viscous, rel=OTF_VISCOUS_TOLERANCE)


def test_control_polar_speed_and_mass_must_be_positive(plane: flow5.Plane) -> None:
    with pytest.raises(ValueError, match="velocity range must be > 0"):
        flow5.create_polar(plane, flow5.ControlPolar(velocity=(0.0, 10.0)), "c")
    with pytest.raises(ValueError, match="mass range must be > 0"):
        flow5.create_polar(plane, flow5.ControlPolar(velocity=(10.0, 10.0), mass=(-1.0, 1.0)), "c")


def test_results_table_and_dataframe(plane: flow5.Plane) -> None:
    results = flow5.run(plane, flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0), "table"), [0.0, 2.0])

    assert results.table["cl"].shape == (2,)
    assert all(math.isfinite(value) for value in results.table["cd_induced"])
    pandas = pytest.importorskip("pandas")
    frame = results.to_dataframe()
    assert isinstance(frame, pandas.DataFrame)
    assert pandas.DataFrame(results.table).equals(frame)


def test_t8_rejects_points_close_in_all_values_even_if_not_adjacent(plane: flow5.Plane) -> None:
    polar = flow5.create_polar(plane, flow5.OperatingPointsPolar(), "T8 close")
    with pytest.raises(ValueError, match="differ by at least"):
        flow5.run_points(plane, polar, [(0.0, 0.0, 10.0), (0.0001, 5.0, 10.0), (0.0002, 0.0, 10.0)])


def test_t6_cog_range_moves_the_moment_reference(plane: flow5.Plane) -> None:
    cog_end = 0.28
    spec = flow5.ControlPolar(velocity=(10.0, 10.0), alpha=(0.0, 0.0), cog_x=(plane.cog[0], cog_end))
    t6 = flow5.run(plane, flow5.create_polar(plane, spec, "T6 cog"), [0.0, 1.0]).points
    inertia = flow5.Inertia(mass=plane.total_mass, cog=(cog_end, 0.0, plane.cog[2]))
    shifted = flow5.FixedSpeedPolar(velocity=10.0, inertia=inertia)
    t1 = flow5.run(plane, flow5.create_polar(plane, shifted, "T1 cog"), [0.0]).points[0]

    assert t6[1].cm != pytest.approx(t6[0].cm, abs=1e-3)
    assert t6[1].cm == pytest.approx(t1.cm, abs=CONSISTENCY_TOLERANCE)


def test_missing_points_warn(plane: flow5.Plane) -> None:
    polar = flow5.create_polar(plane, flow5.StabilityPolar(flap_gains=PITCH), "T7 no trim")
    with pytest.warns(flow5.MissingPointsWarning, match="1 of 2"):
        results = flow5.run(plane, polar, [-3.0, 5.0])  # no trim with positive lift for TE down (flying wing)
    assert [opp.ctrl for opp in results.points] == [-3.0]
    assert "Unsuccessful attempt to trim the model for control position = 5.00" in results.log
    assert "Unsuccessful attempt to trim the model for control position = 5.00 - skipping." in results.log_issues
    assert not any("Calculating" in line for line in results.log_issues)


def test_ambiguous_inputs_are_rejected(plane: flow5.Plane) -> None:
    with pytest.raises(ValueError, match="given twice"):
        flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0, flaps={LEFT: 1.0, (0, 0): 2.0}), "twice")
    with pytest.raises(ValueError, match="ground_height"):
        flow5.FixedSpeedPolar(velocity=10.0, ground_height=0.0)
