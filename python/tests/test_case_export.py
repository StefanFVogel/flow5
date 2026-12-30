"""Case export: built, XML and .fl5 planes back to case descriptions; round trips give the same results."""

import dataclasses
from pathlib import Path

import pytest
from test_plane_run import DATA, make_planerun4_case

import flow5
from flow5 import case as fcase
from flow5 import case_export

CASE_FILE = DATA / "flying_wing_case.yaml"
ALPHAS = [0.0, 4.0]
REBUILD_TOLERANCE = 1e-9  # a rebuilt plane differs from the first build in the last digits only
RESULT_TOLERANCE = 2e-3  # foils exported as .dat get their camber line from the repanelled nodes
EXTRA_POLARS = [
    {"name": "T6", "type": "control", "velocity": [10.0, 15.0], "flaps": {"Main wing_flap_1": [-2.0, 2.0]}},
    {
        "name": "T4",
        "type": "fixed_alpha",
        "alpha": 3.0,
        "ground_height": 0.5,
        "reference": "custom",
        "reference_dimensions": [0.5, 2.0, 0.25],
        "inertia": {"mass": 1.0, "cog": [0.25, 0.0, 0.0], "iyy": 0.02},
        "viscous_drag": "interpolated",
        "method": "vlm2",
    },
    {"name": "T5", "type": "sideslip", "alpha": 2.0, "velocity": 12.0, "flaps": {"Main wing_flap_2": 1.5}},
]


def full_case() -> fcase.Case:
    case = fcase.load_case(CASE_FILE)
    extra = fcase.case_from_dict({"polars": EXTRA_POLARS}).polars
    return dataclasses.replace(case, polars=case.polars + extra)


def build(case: fcase.Case) -> fcase.CaseObjects:
    objects = fcase.build_case(case)
    assert objects.plane is not None
    return objects


def t1_results(objects: fcase.CaseObjects) -> tuple[list[float], list[float]]:
    assert objects.plane is not None
    polar = flow5.create_polar(
        objects.plane, flow5.FixedSpeedPolar(velocity=15.0, flaps={"Main wing_flap_1": 3.0}), "check"
    )
    results = flow5.run(objects.plane, polar, ALPHAS)
    return [opp.cl for opp in results.points], [opp.cm for opp in results.points]


def test_case_to_plane_to_case_is_identical_and_gives_the_same_results() -> None:
    case = full_case()
    objects = build(case)
    plane = objects.plane
    assert plane is not None
    exported = case_export.case_from_plane(plane, list(objects.polars.values()), known_foils=case.foils)
    expected = t1_results(objects)

    assert fcase.case_to_dict(exported) == fcase.case_to_dict(case)
    flow5.reset()
    cl, cm = t1_results(build(exported))
    assert cl == pytest.approx(expected[0], rel=REBUILD_TOLERANCE) and cm == pytest.approx(
        expected[1], rel=REBUILD_TOLERANCE
    )


def test_foils_without_description_are_written_as_dat_files(tmp_path: Path) -> None:
    case = fcase.load_case(CASE_FILE)
    objects = build(case)
    assert objects.plane is not None
    expected = t1_results(objects)
    exported = case_export.case_from_plane(objects.plane, [objects.polars["T7"]], foil_dir=tmp_path)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["NACA 0010 elevon.dat", "NACA 0010.dat"]
    assert [foil.te_flap_hinge for foil in exported.foils] == [None, fcase.Hinge(x_hinge=0.75, y_hinge=0.5)]
    flow5.reset()
    rebuilt = build(exported)
    cl, cm = t1_results(rebuilt)
    assert cl == pytest.approx(expected[0], rel=RESULT_TOLERANCE) and cm == pytest.approx(
        expected[1], rel=RESULT_TOLERANCE
    )
    assert rebuilt.plane is not None
    again = case_export.case_from_plane(rebuilt.plane, [rebuilt.polars["T7"]], foil_dir=tmp_path / "again")
    assert dataclasses.replace(again, foils=exported.foils) == exported


def test_project_file_converts_to_a_case(tmp_path: Path) -> None:
    case = fcase.load_case(CASE_FILE)
    objects = build(case)
    expected = t1_results(objects)
    flow5.save_project(str(tmp_path / "wing.fl5"))

    exported = case_export.case_from_project(tmp_path / "wing.fl5", tmp_path, plane_name="Flying wing")
    relative = case_export.relative_paths(exported, tmp_path)

    assert [polar.name for polar in exported.polars] == ["T1", "T7", "check"]
    assert [foil.dat for foil in relative.foils] == ["NACA 0010.dat", "NACA 0010 elevon.dat"]
    assert exported.polars[1] == case.polars[1] and [m.name for m in exported.mixes] == ["pitch", "roll"]
    flow5.reset()
    objects = build(dataclasses.replace(exported, polars=exported.polars[:2]))
    cl, cm = t1_results(objects)
    assert cl == pytest.approx(expected[0], rel=RESULT_TOLERANCE) and cm == pytest.approx(
        expected[1], rel=RESULT_TOLERANCE
    )


def test_planes_from_xml_export_their_polar(tmp_path: Path) -> None:
    case = fcase.load_case(CASE_FILE)
    fcase.build_case(dataclasses.replace(case, plane=None, polars=()))
    plane = flow5.Plane.from_xml(str(DATA / "flying_wing_elevons.xml"))
    polar = flow5.PlanePolar.from_xml(str(DATA / "flying_wing_t1.xml"), plane)
    exported = case_export.case_from_plane(plane, [polar], foil_dir=tmp_path, known_foils=case.foils)

    assert exported.foils == case.foils
    assert exported.polars[0].type == "fixed_speed" and exported.polars[0].velocity == 15.0  # type: ignore[union-attr]


def test_planes_with_a_fuselage_have_no_case() -> None:
    plane, _ = make_planerun4_case()

    with pytest.raises(fcase.CaseError, match="^plane: plane '.*' has a fuselage"):
        case_export.case_from_plane(plane)


def test_unknown_foils_need_a_folder() -> None:
    objects = build(fcase.load_case(CASE_FILE))
    assert objects.plane is not None

    with pytest.raises(fcase.CaseError, match="^foils: foil 'NACA 0010' is not described"):
        case_export.case_from_plane(objects.plane)


def test_changed_dat_files_are_only_replaced_on_request(tmp_path: Path) -> None:
    objects = build(fcase.load_case(CASE_FILE))
    assert objects.plane is not None
    case_export.case_from_plane(objects.plane, foil_dir=tmp_path)
    edited = tmp_path / "NACA 0010.dat"
    edited.write_text("edited", encoding="utf-8")

    case_export.case_from_plane(objects.plane, foil_dir=tmp_path / "unchanged")
    with pytest.raises(fcase.CaseError, match="^foils: .*NACA 0010.dat exists with other contents"):
        case_export.case_from_plane(objects.plane, foil_dir=tmp_path)
    case_export.case_from_plane(objects.plane, foil_dir=tmp_path, overwrite=True)
    assert edited.read_text(encoding="utf-8") != "edited"


def test_polars_for_the_other_mesh_kind_are_refused(tmp_path: Path) -> None:
    build(fcase.load_case(CASE_FILE))
    flow5.save_project(str(tmp_path / "wing.fl5"))

    with pytest.raises(fcase.CaseError, match=r"^polars\[0\]\.thin_surfaces: .*thick_surfaces=False"):
        case_export.case_from_project(tmp_path / "wing.fl5", tmp_path, thick_surfaces=True)
