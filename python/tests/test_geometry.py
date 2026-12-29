"""Plane geometry built in Python (#5): FlyingWingFlaps without XML, checked against the XML variant and C++."""

import math
from pathlib import Path

import numpy as np
import pytest
from test_plane_run import (
    DATA,
    ELEVON_ANGLES,
    FLYING_WING_ALPHAS,
    FLYING_WING_REFERENCE_DECIMALS,
    MAX_THREADS,
    REFERENCE,
    ROUNDING_EPSILON,
    flying_wing_polar,
    make_flying_wing,
    read_csv,
)

import flow5

ROOT_FOIL = "NACA 0010"
ELEVON_FOIL = "NACA 0010 elevon"
FLYING_WING_NAME = "Flying wing elevons"
PYTHON_PLANE_NAME = "Flying wing (Python)"
NX_PANELS = 12


def flying_wing_spec() -> flow5.WingSpec:
    """Main wing of API_examples/FlyingWingFlaps: elevons on the outer panels (kink to tip)."""
    return flow5.WingSpec(
        name="Main wing",
        structural_mass=0.40,
        sections=[
            flow5.Section(y=0.00, chord=0.30, foil=ROOT_FOIL, nx=NX_PANELS, ny=7),
            flow5.Section(y=0.40, chord=0.24, offset=0.18, twist=-1.0, foil=ELEVON_FOIL, nx=NX_PANELS, ny=13),
            flow5.Section(y=1.00, chord=0.15, offset=0.45, twist=-4.0, foil=ELEVON_FOIL, nx=NX_PANELS, ny=13),
        ],
    )


PAYLOAD = flow5.PointMass(0.45, (0.21, 0.0, 0.0), "Payload")


def build_flying_wing(name: str = PYTHON_PLANE_NAME) -> flow5.Plane:
    return flow5.build_plane(name, [flying_wing_spec()], [PAYLOAD])


def test_python_geometry_equals_xml_geometry() -> None:
    xml_plane = make_flying_wing()
    plane = build_flying_wing()

    assert plane.wing_names == xml_plane.wing_names == ["Main wing"]
    assert plane.flap_counts == xml_plane.flap_counts == [2]
    for attribute in ("projected_span", "projected_area", "mac", "total_mass", "cog"):
        assert getattr(plane, attribute) == getattr(xml_plane, attribute), attribute


def test_flaps_are_named_from_left_to_right_tip() -> None:
    make_flying_wing()
    flaps = build_flying_wing().flaps

    assert [(flap.wing, flap.index, flap.name, flap.side) for flap in flaps] == [
        (0, 0, "Main wing_flap_1", "left"),
        (0, 1, "Main wing_flap_2", "right"),
    ]


def test_python_plane_reproduces_cpp_elevon_sweep() -> None:
    make_flying_wing()
    plane = build_flying_wing()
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
            assert opp.cl == pytest.approx(float(row["CL"]), abs=tolerance)
            assert opp.cm == pytest.approx(float(row["Cm"]), abs=tolerance)
            assert opp.flap_moments[0] == pytest.approx([float(row["HM_left"]), float(row["HM_right"])], abs=tolerance)


def test_python_and_xml_planes_give_identical_polars() -> None:
    xml_plane = make_flying_wing()
    plane = build_flying_wing()
    results = []
    for target in (xml_plane, plane):
        polar = flying_wing_polar(target, "compare")
        polar.set_flap_angles(0, [-3.0, -3.0])
        flow5.run_plane(target, polar, FLYING_WING_ALPHAS, max_threads=MAX_THREADS)
        results.append(polar.data())

    for column, values in results[0].items():
        np.testing.assert_array_equal(results[1][column], values, err_msg=column)


def test_wing_spec_validation() -> None:
    with pytest.raises(ValueError, match="at least 2 sections"):
        flow5.WingSpec("w", [flow5.Section(y=0.0, chord=0.3, foil=ROOT_FOIL)])
    with pytest.raises(ValueError, match="start at 0 and increase"):
        flow5.WingSpec(
            "w", [flow5.Section(y=0.0, chord=0.3, foil=ROOT_FOIL), flow5.Section(y=0.0, chord=0.2, foil=ROOT_FOIL)]
        )
    with pytest.raises(ValueError, match="chord > 0"):
        flow5.Section(y=0.0, chord=0.0, foil=ROOT_FOIL)
    with pytest.raises(ValueError, match="finite"):
        flow5.Section(y=0.0, chord=math.nan, foil=ROOT_FOIL)
    with pytest.raises(ValueError, match="'SPIRAL' is not a valid PanelDistribution"):
        flow5.Section(y=0.0, chord=0.3, foil=ROOT_FOIL, x_distribution="SPIRAL")  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match="'canard' is not a valid WingType"):
        flow5.WingSpec("w", flying_wing_spec().sections, type="canard")  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match="mass must be >= 0"):
        flow5.PointMass(-1.0, (0.0, 0.0, 0.0))


def test_build_plane_rejects_missing_foils_and_duplicates() -> None:
    with pytest.raises(ValueError, match="not in the database"):
        build_flying_wing()
    assert flow5.plane_names() == []

    make_flying_wing()
    with pytest.raises(ValueError, match="already exists"):
        build_flying_wing(FLYING_WING_NAME)
    with pytest.raises(ValueError, match="1 to"):
        flow5.build_plane("empty", [])


def test_wing_names_must_be_unique(tmp_path: Path) -> None:
    make_flying_wing()
    with pytest.raises(ValueError, match="two wings named 'Main wing'"):
        flow5.build_plane("twin", [flying_wing_spec(), flying_wing_spec()])

    xml = (DATA / "flying_wing_elevons.xml").read_text(encoding="utf-8")
    start, end = xml.index("<wing>"), xml.index("</wing>") + len("</wing>")
    twin = tmp_path / "twin.xml"
    twin.write_text(xml[:end] + xml[start:end] + xml[end:], encoding="utf-8")
    with pytest.raises(ValueError, match="two wings named 'Main wing'"):
        flow5.Plane.from_xml(str(twin), name="twin")
    assert "twin" not in flow5.plane_names()


def fin_spec(foil: str = ROOT_FOIL, tip_y: float = 0.15) -> flow5.WingSpec:
    return flow5.WingSpec(
        name="Fin",
        type=flow5.WingType.FIN,
        position=(0.5, 0.0, 0.0),
        rx=-90.0,
        symmetric=False,
        sections=[
            flow5.Section(y=0.0, chord=0.12, foil=foil, nx=6, ny=4),
            flow5.Section(y=tip_y, chord=0.08, offset=0.04, foil=foil, nx=6),
        ],
    )


def test_fin_is_single_sided_by_default() -> None:
    make_flying_wing()
    fin = fin_spec(ELEVON_FOIL)
    plane = flow5.build_plane("With fin", [flying_wing_spec(), fin], [PAYLOAD])

    assert (fin.two_sided, fin.closed_inner_side) == (False, True)
    assert (flying_wing_spec().two_sided, flying_wing_spec().closed_inner_side) == (True, False)
    assert plane.wing_names == ["Main wing", "Fin"]
    assert plane.flap_counts == [2, 1]
    assert [(flap.name, flap.side) for flap in plane.flaps if flap.wing == 1] == [("Fin_flap_1", "single")]
    assert plane.projected_span == pytest.approx(2.0)


def test_sections_closer_than_the_core_minimum_are_rejected() -> None:
    with pytest.raises(ValueError, match="by more than"):
        fin_spec(tip_y=5e-5)


def test_symmetric_wing_cannot_have_a_separate_left_foil() -> None:
    sections = [
        flow5.Section(y=0.0, chord=0.3, foil=ELEVON_FOIL, left_foil=ROOT_FOIL),
        flow5.Section(y=1.0, chord=0.2, foil=ELEVON_FOIL, left_foil=ROOT_FOIL),
    ]
    with pytest.raises(ValueError, match="symmetric wing"):
        flow5.WingSpec("w", sections)
    asymmetric = flow5.WingSpec("w", sections, symmetric=False)
    make_flying_wing()

    flaps = flow5.build_plane("asymmetric", [asymmetric]).flaps
    assert [(flap.name, flap.side) for flap in flaps] == [("w_flap_1", "right")]


def make_hinged_foils() -> tuple[flow5.Foil, flow5.Foil]:
    root = flow5.Foil.naca(10, panels=200, name=ROOT_FOIL)
    tip = flow5.Foil.naca(2412, panels=200, name="NACA 2412")
    tip.set_te_flap(0.7, 0.4)
    tip.set_le_flap(0.15)
    return root, tip


def test_foil_hinges() -> None:
    root, tip = make_hinged_foils()

    assert root.te_hinge is None
    assert root.le_hinge is None
    assert tip.te_hinge == pytest.approx((0.7, 0.4))
    assert tip.le_hinge == pytest.approx((0.15, 0.5))
    with pytest.raises(ValueError, match="x_hinge"):
        tip.set_le_flap(1.2)


def test_foil_interpolation() -> None:
    root, tip = make_hinged_foils()
    half = flow5.Foil.interpolate(root, tip, 0.5, name="mix")
    same = flow5.Foil.interpolate(root, tip, 0.0, name="as root")
    upper_surface_peak = half.coordinates[:, 1].max()
    half.repanel(120, 0.5)

    assert half.te_hinge is None
    assert half.le_hinge is None
    assert half.max_thickness == pytest.approx(0.5 * (root.max_thickness + tip.max_thickness), rel=1e-2)
    assert half.coordinates[:, 1].max() == pytest.approx(upper_surface_peak, rel=1e-3)
    assert same.max_thickness == pytest.approx(root.max_thickness, rel=1e-3)
    with pytest.raises(ValueError, match="fraction"):
        flow5.Foil.interpolate(root, tip, 1.5, name="bad")
    with pytest.raises(ValueError, match="already exists"):
        flow5.Foil.interpolate(root, tip, 0.5, name="mix")


def test_foil_dat_export() -> None:
    _, tip = make_hinged_foils()
    lines = tip.to_dat().splitlines()

    assert lines[0] == "NACA 2412"
    assert len(lines) - 1 == len(tip.coordinates)
    np.testing.assert_allclose([[float(v) for v in line.split()] for line in lines[1:]], tip.coordinates, atol=1e-7)
