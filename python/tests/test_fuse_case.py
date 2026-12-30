"""Fuselages in cases (#22): PlaneRun4 from XML to a case and back gives the same plane and polar."""

import io
import json
from pathlib import Path

import pytest
from test_fuse_build import PLANERUN4_FUSE
from test_plane_run import (
    DATA,
    FOIL_BUNCHING,
    MAX_THREADS,
    PLANERUN4_ALPHAS,
    PLANERUN4_FOIL_PANELS,
    PLANERUN4_FOIL_POINTS,
    PLANERUN4_FOILS,
    PLANERUN4_FUSE_CURVATURE,
    PLANERUN4_FUSE_MAX_SIZE,
    PLANERUN4_FUSE_MIN_SIZE,
    PLANERUN4_FUSE_WINGS,
    PLANERUN4_HINGE,
    assert_matches_planerun4_reference,
    make_planerun4_case,
)

import flow5
from flow5 import case as fcase
from flow5 import case_export
from flow5.cli import ExitCode
from flow5.cli import main as cli_main

PLANERUN4_FOIL_CASES = tuple(
    fcase.FoilCase(
        name=name,
        naca=f"{digits:04d}",
        panels=PLANERUN4_FOIL_POINTS,
        repanel=fcase.Repanel(panels=PLANERUN4_FOIL_PANELS, bunching=FOIL_BUNCHING),
        te_flap_hinge=fcase.Hinge(x_hinge=PLANERUN4_HINGE[0], y_hinge=PLANERUN4_HINGE[1]),
    )
    for name, digits in PLANERUN4_FOILS.items()
)
GEOMETRY = ("projected_span", "projected_area", "mac", "total_mass", "cog")
REBUILD_TOLERANCE = 1e-12
MAIN_WING_XML_SECTIONS = 5  # two of them at y = 1.4
ELEVATOR = 1


def planerun4_export() -> tuple[fcase.Case, dict[str, object]]:
    """Case of the PlaneRun4 XML plane and its T1 polar, and the geometry of the XML plane."""
    plane, polar = make_planerun4_case()
    case = case_export.case_from_plane(plane, [polar], known_foils=PLANERUN4_FOIL_CASES)
    return case, {name: getattr(plane, name) for name in GEOMETRY}


def build_meshed_plane(case: fcase.Case) -> flow5.Plane:
    """Foils and plane of the case, with the conforming fuselage mesh of PlaneRun4."""
    for foil in case.foils:
        fcase.build_foil(foil)
    assert case.plane is not None
    plane = fcase.build_plane_case(case.plane)
    plane.mesh_fuse(PLANERUN4_FUSE_WINGS, PLANERUN4_FUSE_CURVATURE, PLANERUN4_FUSE_MIN_SIZE, PLANERUN4_FUSE_MAX_SIZE)
    return plane


def test_exported_planerun4_has_its_fuselage_and_buildable_wings() -> None:
    case, _ = planerun4_export()
    assert case.plane is not None and case.plane.fuse is not None

    assert fcase.fuse_spec(case.plane.fuse) == PLANERUN4_FUSE
    main_wing, elevator = case.plane.wings[0], case.plane.wings[ELEVATOR]
    assert [section.y for section in main_wing.sections] == [0.0, 0.75, 1.4, 1.5]
    assert len(main_wing.sections) == MAIN_WING_XML_SECTIONS - 1
    assert elevator.sections[-1].ny == 1


def test_planerun4_case_rebuilds_the_same_plane_and_polar() -> None:
    case, xml_geometry = planerun4_export()
    reread = fcase.case_from_dict(json.loads(json.dumps(fcase.case_to_dict(case))))
    assert reread == case
    flow5.reset()

    plane = build_meshed_plane(reread)
    for name, value in xml_geometry.items():
        assert getattr(plane, name) == pytest.approx(value, rel=REBUILD_TOLERANCE, abs=REBUILD_TOLERANCE), name
    assert case_export.case_from_plane(plane, known_foils=PLANERUN4_FOIL_CASES).plane == case.plane

    polar = fcase.create_polar_case(plane, reread.polars[0])
    flow5.run_plane(plane, polar, PLANERUN4_ALPHAS, max_threads=MAX_THREADS)
    assert_matches_planerun4_reference(polar)


def test_fuse_case_builds_like_fuse_spec() -> None:
    assert fcase.fuse_spec(fuse_case(planerun4_fuse_data())) == PLANERUN4_FUSE


def test_a_plane_from_xml_takes_its_fuselage_from_the_file() -> None:
    plane = fcase.PlaneCase(name="p", xml=str(DATA / "flying_wing_elevons.xml"), fuse=fuse_case(planerun4_fuse_data()))

    with pytest.raises(fcase.CaseError, match=r"^plane\.fuse: "):
        fcase.build_plane_case(plane)


def test_invalid_fuse_cases_name_the_field() -> None:
    too_high_degree = planerun4_fuse_data() | {"u_degree": len(PLANERUN4_FUSE.frames)}
    with pytest.raises(fcase.CaseError, match=r"^plane\.fuse: .*u_degree"):
        fcase.fuse_spec(fuse_case(too_high_degree))

    frames = [frame_data(frame) for frame in PLANERUN4_FUSE.frames]
    frames[1] = {"x": PLANERUN4_FUSE.frames[1].x, "points": [[0.0, 0.1]]}
    with pytest.raises(fcase.CaseError, match=r"^plane\.fuse\.frames\[1\]: .*at least 2 points"):
        fcase.fuse_spec(fuse_case(planerun4_fuse_data() | {"frames": frames}))


def frame_data(frame: flow5.Frame) -> dict[str, object]:
    return {"x": frame.x, "points": [list(point) for point in frame.points]}


def planerun4_fuse_data() -> dict[str, object]:
    """The PlaneRun4 fuselage as plain case data (JSON/YAML), with default fields left out."""
    return {
        "name": PLANERUN4_FUSE.name,
        "structural_mass": PLANERUN4_FUSE.structural_mass,
        "frames": [frame_data(frame) for frame in PLANERUN4_FUSE.frames],
    }


def fuse_case(data: dict[str, object]) -> fcase.FuseCase:
    """Fuselage case read from plain data like a case file."""
    case = fcase.case_from_dict({"plane": {"name": "p", "fuse": data}})
    assert case.plane is not None and case.plane.fuse is not None
    return case.plane.fuse


def test_cli_converts_and_analyzes_a_case_with_fuselage(tmp_path: Path) -> None:
    case, _ = planerun4_export()
    case_file, project, back = (
        tmp_path / "planerun4.yaml",
        tmp_path / "planerun4.fl5",
        tmp_path / "back" / "planerun4.yaml",
    )
    back.parent.mkdir()
    fcase.save_case(case, case_file)
    polar_name = case.polars[0].name

    assert cli_main(["convert", str(case_file), str(project)], io.StringIO(), io.StringIO()) == ExitCode.OK
    assert cli_main(["convert", str(project), str(back)], io.StringIO(), io.StringIO()) == ExitCode.OK
    output = io.StringIO()
    analyze = ["plane", "analyze", str(case_file), "--polar", polar_name, "--alpha", "2", "-f", "json"]
    assert cli_main(analyze, output, io.StringIO()) == ExitCode.OK

    converted = fcase.load_case(back)
    assert converted.plane is not None and case.plane is not None
    assert converted.plane.fuse == case.plane.fuse
    assert json.loads(output.getvalue())["rows"][0]["cl"] > 0.0
