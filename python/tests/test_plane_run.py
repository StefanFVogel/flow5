"""Python ports of API_examples/PlaneRun4 and FlyingWingFlaps (#3), checked against the C++ outputs."""

import csv
import math
from pathlib import Path

import numpy as np
import pytest

import flow5

REPO_ROOT = Path(__file__).resolve().parents[2]
PLANERUN4_XML = REPO_ROOT / "API_examples" / "PlaneRun4" / "xml"
DATA = Path(__file__).parent / "data"
REFERENCE = Path(__file__).parent / "reference"

PLANERUN4_FOILS = {"NACA 2413": 2413, "NACA 0009": 9}
PLANERUN4_FOIL_POINTS = 200
PLANERUN4_FOIL_PANELS = 149
PLANERUN4_HINGE = (0.75, 0.5)
PLANERUN4_FLAP_COUNTS = [6, 2, 1]
PLANERUN4_FLAP_ANGLES = [[0.0, -5.0, 0.0, 0.0, 5.0, 0.0], [3.0, 3.0], [0.0]]
FOIL_BUNCHING = 0.7
PLANERUN4_FUSE_WINGS = [0, 2]  # main wing and fin, in file order
PLANERUN4_FUSE_CURVATURE = 30
PLANERUN4_FUSE_MIN_SIZE = 0.030
PLANERUN4_FUSE_MAX_SIZE = 0.1
PLANERUN4_ALPHAS = [float(alpha) for alpha in range(-3, 14)]
MAX_THREADS = 16
SIGNIFICANT_DIGITS = 5  # the core exports plane polars with {:11.5g}
NOISE_FLOOR = 1e-7  # tolerance for values printed as 0

FLYING_WING_FOIL_DIGITS = 10
FLYING_WING_FOIL_POINTS = 200
FLYING_WING_FOIL_PANELS = 150
FLYING_WING_ROOT_FOIL = "NACA 0010"
FLYING_WING_ELEVON_FOIL = "NACA 0010 elevon"
ELEVON_HINGE = (0.75, 0.5)
ELEVON_ANGLES = [-10.0, -5.0, 0.0, 5.0, 10.0]
FLYING_WING_ALPHAS = [-2.0, 0.0, 2.0, 4.0, 6.0, 8.0]
FLYING_WING_REFERENCE_DECIMALS = 5
ROUNDING_EPSILON = 1e-12


def significant_digit_tolerance(text: str) -> float:
    """Half a unit of the last significant digit of a value printed with {:.5g}."""
    value = float(text)
    if value == 0.0:
        return NOISE_FLOOR
    exponent = math.floor(math.log10(abs(value)))
    return max(0.5 * 10.0 ** (exponent - SIGNIFICANT_DIGITS + 1), NOISE_FLOOR) + ROUNDING_EPSILON


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def assert_matches_planerun4_reference(polar: flow5.PlanePolar) -> None:
    """All polar columns equal the C++ PlaneRun4 output within its 5 printed significant digits."""
    reference = read_csv(REFERENCE / "planerun4_polar.csv")
    data = polar.data()
    assert polar.size == len(reference)
    assert set(data) == set(reference[0])
    for column in reference[0]:
        expected = np.array([float(row[column]) for row in reference])
        tolerance = np.array([significant_digit_tolerance(row[column]) for row in reference])
        deviation = np.abs(data[column] - expected)
        assert np.all(deviation <= tolerance), f"{column}: max deviation {deviation.max():.3g}"


def make_planerun4_foils() -> None:
    """The foils of PlaneRun4, with the trailing-edge hinges that its polar XML deflects."""
    for name, digits in PLANERUN4_FOILS.items():
        foil = flow5.Foil.naca(digits, panels=PLANERUN4_FOIL_POINTS, name=name)
        foil.repanel(PLANERUN4_FOIL_PANELS, FOIL_BUNCHING)
        foil.set_te_flap(*PLANERUN4_HINGE)


def make_planerun4_case() -> tuple[flow5.Plane, flow5.PlanePolar]:
    """Foils, plane with conforming fuselage mesh and inviscid T1 polar as in PlaneRun4."""
    make_planerun4_foils()
    plane = flow5.Plane.from_xml(str(PLANERUN4_XML / "plane.xml"))
    plane.mesh_fuse(PLANERUN4_FUSE_WINGS, PLANERUN4_FUSE_CURVATURE, PLANERUN4_FUSE_MIN_SIZE, PLANERUN4_FUSE_MAX_SIZE)
    polar = flow5.PlanePolar.from_xml(str(PLANERUN4_XML / "T1-20.0 m_s-TriUniform-ThinSurf.xml"), plane)
    polar.viscous = False
    return plane, polar


def make_flying_wing() -> flow5.Plane:
    """Flying wing of FlyingWingFlaps: plain root foil, elevon foil with a hinge at 75 % chord."""
    flow5.Foil.naca(FLYING_WING_FOIL_DIGITS, panels=FLYING_WING_FOIL_POINTS, name=FLYING_WING_ROOT_FOIL).repanel(FLYING_WING_FOIL_PANELS, FOIL_BUNCHING)
    elevon = flow5.Foil.naca(FLYING_WING_FOIL_DIGITS, panels=FLYING_WING_FOIL_POINTS, name=FLYING_WING_ELEVON_FOIL)
    elevon.repanel(FLYING_WING_FOIL_PANELS, FOIL_BUNCHING)
    elevon.set_te_flap(*ELEVON_HINGE)
    return flow5.Plane.from_xml(str(DATA / "flying_wing_elevons.xml"))


def flying_wing_polar(plane: flow5.Plane, name: str) -> flow5.PlanePolar:
    return flow5.PlanePolar.from_xml(str(DATA / "flying_wing_t1.xml"), plane, name=name)


def test_planerun4_polar_matches_cpp_example() -> None:
    plane, polar = make_planerun4_case()
    opps = flow5.run_plane(plane, polar, PLANERUN4_ALPHAS, max_threads=MAX_THREADS)

    assert [opp.alpha for opp in opps] == PLANERUN4_ALPHAS
    assert_matches_planerun4_reference(polar)


def test_planerun4_polar_deflects_the_flaps_of_its_xml() -> None:
    plane, polar = make_planerun4_case()

    assert plane.flap_counts == PLANERUN4_FLAP_COUNTS
    assert [polar.flap_angles(wing) for wing in range(polar.flap_wing_count)] == PLANERUN4_FLAP_ANGLES


def test_flying_wing_matches_cpp_reference_geometry() -> None:
    plane = make_flying_wing()

    assert plane.flap_counts == [2]
    assert plane.projected_span == pytest.approx(2.0)
    assert plane.projected_area == pytest.approx(0.45)
    assert plane.total_mass == pytest.approx(0.85)
    assert plane.cog[0] == pytest.approx(0.2422, abs=5e-5)


def test_flying_wing_elevon_sweep_matches_cpp_example() -> None:
    plane = make_flying_wing()
    reference = {
        (float(row["delta"]), float(row["alpha"])): row for row in read_csv(REFERENCE / "flying_wing_elevons_t1.csv")
    }
    tolerance = 0.5 * 10.0**-FLYING_WING_REFERENCE_DECIMALS + ROUNDING_EPSILON

    for delta in ELEVON_ANGLES:
        polar = flying_wing_polar(plane, f"elevons {delta:+g}")
        polar.set_flap_angles(0, [delta, delta])
        opps = flow5.run_plane(plane, polar, FLYING_WING_ALPHAS, max_threads=MAX_THREADS)

        assert [opp.alpha for opp in opps] == FLYING_WING_ALPHAS
        for opp in opps:
            row = reference[(delta, opp.alpha)]
            hinge_left, hinge_right = opp.flap_moments[0]
            assert opp.cl == pytest.approx(float(row["CL"]), abs=tolerance)
            assert opp.cm == pytest.approx(float(row["Cm"]), abs=tolerance)
            assert hinge_left == pytest.approx(float(row["HM_left"]), abs=tolerance)
            assert hinge_right == pytest.approx(float(row["HM_right"]), abs=tolerance)


def test_flap_angles_must_match_the_plane() -> None:
    polar = flying_wing_polar(make_flying_wing(), "flaps")

    assert polar.flap_angles(0) == [0.0, 0.0]
    with pytest.raises(ValueError, match="2 flap"):
        polar.set_flap_angles(0, [1.0])
    with pytest.raises(ValueError, match="wing index"):
        polar.set_flap_angles(1, [1.0, 1.0])
    with pytest.raises(ValueError, match="finite"):
        polar.set_flap_angles(0, [1.0, math.nan])


def test_polar_cannot_change_after_results() -> None:
    plane = make_flying_wing()
    polar = flying_wing_polar(plane, "frozen")
    flow5.run_plane(plane, polar, [FLYING_WING_ALPHAS[0]])

    with pytest.raises(RuntimeError, match="already has results"):
        polar.set_flap_angles(0, [1.0, 1.0])
    with pytest.raises(RuntimeError, match="already has results"):
        polar.viscous = True


def remesh_planerun4_fuse(plane: flow5.Plane, discard_results: bool = False) -> str:
    return plane.mesh_fuse(
        PLANERUN4_FUSE_WINGS,
        PLANERUN4_FUSE_CURVATURE,
        PLANERUN4_FUSE_MIN_SIZE,
        PLANERUN4_FUSE_MAX_SIZE,
        discard_results=discard_results,
    )


def test_geometry_change_after_a_run_is_rejected() -> None:
    plane, polar = make_planerun4_case()
    flow5.run_plane(plane, polar, PLANERUN4_ALPHAS[:1])

    with pytest.raises(RuntimeError, match="has results; pass discard_results=True"):
        remesh_planerun4_fuse(plane)
    with pytest.raises(ValueError, match="min_size"):
        plane.mesh_fuse(PLANERUN4_FUSE_WINGS, PLANERUN4_FUSE_CURVATURE, 1e-9, PLANERUN4_FUSE_MAX_SIZE, discard_results=True)
    assert polar.size == 1


def test_geometry_change_can_discard_the_results() -> None:
    plane, polar = make_planerun4_case()
    flow5.run_plane(plane, polar, PLANERUN4_ALPHAS[:1])

    remesh_planerun4_fuse(plane, discard_results=True)

    assert polar.size == 0
    polar.viscous = False
    opps = flow5.run_plane(plane, polar, PLANERUN4_ALPHAS[:1])
    assert [opp.alpha for opp in opps] == PLANERUN4_ALPHAS[:1]
    assert polar.size == 1


def test_plane_needs_its_foils() -> None:
    with pytest.raises(ValueError, match="not in the database"):
        flow5.Plane.from_xml(str(DATA / "flying_wing_elevons.xml"))
    assert flow5.plane_names() == []


def test_duplicate_plane_and_polar_names_are_rejected() -> None:
    plane = make_flying_wing()
    flying_wing_polar(plane, "same")

    with pytest.raises(ValueError, match="already exists"):
        flow5.Plane.from_xml(str(DATA / "flying_wing_elevons.xml"))
    with pytest.raises(ValueError, match="already has a polar"):
        flying_wing_polar(plane, "same")


def test_mesh_type_must_match_the_polar() -> None:
    plane = make_flying_wing()
    thick = flow5.Plane.from_xml(str(DATA / "flying_wing_elevons.xml"), name="thick", thick_surfaces=True)
    polar = flying_wing_polar(thick, "thin polar on thick mesh")

    with pytest.raises(ValueError, match="thin surfaces"):
        flow5.run_plane(thick, polar, [0.0])
    with pytest.raises(ValueError, match="belongs to plane"):
        flow5.run_plane(plane, polar, [0.0])


@pytest.mark.parametrize("alphas", [[], [1.0, 1.0005], [0.0, math.nan], [0.0, math.inf]])
def test_invalid_alphas_are_rejected(alphas: list[float]) -> None:
    plane = make_flying_wing()
    with pytest.raises(ValueError, match="angles of attack"):
        flow5.run_plane(plane, flying_wing_polar(plane, "alphas"), alphas)


def test_fuse_mesh_needs_a_fuselage() -> None:
    with pytest.raises(ValueError, match="no fuselage"):
        make_flying_wing().mesh_fuse([0], PLANERUN4_FUSE_CURVATURE, PLANERUN4_FUSE_MIN_SIZE, PLANERUN4_FUSE_MAX_SIZE)


def test_plane_handles_are_invalid_after_reset() -> None:
    plane = make_flying_wing()
    polar = flying_wing_polar(plane, "stale")
    flow5.reset()

    with pytest.raises(RuntimeError, match="no longer exists"):
        _ = plane.mac
    with pytest.raises(RuntimeError, match="no longer exists"):
        _ = polar.size


def test_fuse_mesh_size_is_bounded() -> None:
    for name, digits in PLANERUN4_FOILS.items():
        flow5.Foil.naca(digits, name=name)
    plane = flow5.Plane.from_xml(str(PLANERUN4_XML / "plane.xml"))
    with pytest.raises(ValueError, match="min_size"):
        plane.mesh_fuse(PLANERUN4_FUSE_WINGS, PLANERUN4_FUSE_CURVATURE, 1e-9, PLANERUN4_FUSE_MAX_SIZE)
