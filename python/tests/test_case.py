"""Case descriptions: FlyingWingFlaps from YAML/JSON, field paths in errors, flap sweep and trim against C++."""

import dataclasses
import json
from pathlib import Path

import pydantic
import pytest
from test_plane_run import (
    DATA,
    ELEVON_ANGLES,
    FLYING_WING_ALPHAS,
    FLYING_WING_REFERENCE_DECIMALS,
    MAX_THREADS,
    REFERENCE,
    ROUNDING_EPSILON,
    read_csv,
)

import flow5
from flow5 import case as fcase
from flow5.serialize import sweep_table

CASE_FILE = DATA / "flying_wing_case.yaml"
LEFT, RIGHT = "Main wing_flap_1", "Main wing_flap_2"
TRIM_CONTROL = -3.0
TRIM_ALPHA, TRIM_VELOCITY = 7.859, 7.898  # C++ output of FlyingWingFlaps, 3 decimals


def case_data() -> dict[str, object]:
    return fcase.case_to_dict(fcase.load_case(CASE_FILE), omit_defaults=False)  # type: ignore[return-value]


def test_case_builds_flying_wing_like_python_api() -> None:
    objects = fcase.build_case(fcase.load_case(CASE_FILE))

    assert set(objects.foils) == {"NACA 0010", "NACA 0010 elevon"}
    assert objects.foils["NACA 0010 elevon"].te_hinge == (0.75, 0.5)
    assert objects.plane is not None
    assert [flap.name for flap in objects.plane.flaps] == [LEFT, RIGHT]
    assert objects.plane.projected_span == pytest.approx(2.0)
    assert objects.plane.projected_area == pytest.approx(0.45)
    assert objects.plane.total_mass == pytest.approx(0.85)
    assert [objects.polars[name].type for name in ("T1", "T7")] == [1, 7]


def test_flap_sweep_from_case_reproduces_cpp() -> None:
    case = fcase.load_case(CASE_FILE)
    objects = fcase.build_case(dataclasses.replace(case, polars=()))
    assert objects.plane is not None
    spec = fcase.sweep_spec(fcase.find_polar(case, "T1"), case.mixes)
    mix = next(mix for mix in case.mixes if mix.name == "pitch")
    sweep = flow5.sweep_flaps(
        objects.plane, spec, ELEVON_ANGLES, FLYING_WING_ALPHAS, mix.gains, max_threads=MAX_THREADS
    )
    table = sweep_table(sweep, [flap.name for flap in objects.plane.flaps])
    reference = read_csv(REFERENCE / "flying_wing_elevons_t1.csv")
    tolerance = 0.5 * 10.0**-FLYING_WING_REFERENCE_DECIMALS + ROUNDING_EPSILON

    assert sweep.deflections == tuple(ELEVON_ANGLES) and sweep.missing == 0 and not sweep.cancelled
    assert len(table["cl"]) == len(reference)
    for i, row in enumerate(reference):
        assert_row_matches(table, i, row, tolerance)


def assert_row_matches(table: dict[str, list[float | None]], i: int, row: dict[str, str], tolerance: float) -> None:
    assert (table["deflection"][i], table["alpha"][i]) == (float(row["delta"]), float(row["alpha"]))
    for column, expected in (("cl", "CL"), ("cm", "Cm"), (f"hinge_moment_{LEFT}", "HM_left")):
        assert table[column][i] == pytest.approx(float(row[expected]), abs=tolerance), (column, row)
    assert table[f"hinge_moment_{RIGHT}"][i] == pytest.approx(table[f"hinge_moment_{LEFT}"][i])


def test_sweep_stops_when_progress_callback_returns_false() -> None:
    case = fcase.load_case(CASE_FILE)
    plane = fcase.build_case(dataclasses.replace(case, polars=())).plane
    assert plane is not None
    calls: list[tuple[int, int]] = []

    def progress(done: int, total: int) -> bool:
        calls.append((done, total))
        return done < 2

    spec = flow5.FixedSpeedPolar(velocity=15.0)
    sweep = flow5.sweep_flaps(plane, spec, [-4.0, 0.0, 4.0], [2.0], {LEFT: 1.0, RIGHT: 1.0}, on_step=progress)

    assert calls == [(1, 3), (2, 3)]
    assert sweep.deflections == (-4.0, 0.0) and sweep.skipped == (4.0,) and sweep.cancelled

    last = flow5.sweep_flaps(plane, spec, [6.0], [2.0], {LEFT: 1.0}, name_prefix="last", on_step=lambda d, t: False)
    assert last.deflections == (6.0,) and not last.cancelled


def test_stability_polar_from_case_trims_like_cpp() -> None:
    objects = fcase.build_case(fcase.load_case(CASE_FILE))
    assert objects.plane is not None
    state = flow5.trimmed_state(objects.plane, objects.polars["T7"], TRIM_CONTROL)

    assert state.flaps == {LEFT: TRIM_CONTROL, RIGHT: TRIM_CONTROL}
    assert round(state.alpha, 3) == TRIM_ALPHA and round(state.velocity, 3) == TRIM_VELOCITY
    assert state.stability.control_names == ["pitch", "roll"]


def test_plane_from_xml_with_case_foils_equals_built_plane() -> None:
    case = fcase.load_case(CASE_FILE)
    built = fcase.build_case(dataclasses.replace(case, polars=())).plane
    xml_plane = fcase.build_plane_case(fcase.PlaneCase(name="from xml", xml=str(DATA / "flying_wing_elevons.xml")))

    assert built is not None
    assert xml_plane.flap_counts == built.flap_counts
    for attribute in ("projected_span", "projected_area", "mac", "total_mass", "cog"):
        assert getattr(xml_plane, attribute) == getattr(built, attribute), attribute


def test_json_and_yaml_files_round_trip(tmp_path: Path) -> None:
    case = fcase.load_case(CASE_FILE)
    for suffix in (".json", ".yaml"):
        path = tmp_path / f"case{suffix}"
        fcase.save_case(case, path)
        assert fcase.load_case(path) == fcase.resolve_paths(case, tmp_path)
    saved = json.loads((tmp_path / "case.json").read_text(encoding="utf-8"))
    assert saved["polars"][0] == {"name": "T1", "type": "fixed_speed", "velocity": 15.0}


def test_relative_paths_refer_to_the_case_folder_and_survive_saving(tmp_path: Path) -> None:
    (tmp_path / "case.json").write_text(json.dumps({"foils": [{"name": "f", "dat": "f.dat"}]}), encoding="utf-8")
    loaded = fcase.load_case(tmp_path / "case.json")
    (tmp_path / "other").mkdir()
    fcase.save_case(loaded, tmp_path / "other" / "copy.yaml")

    assert loaded.foils[0].dat == str((tmp_path / "f.dat").resolve())
    assert fcase.load_case(tmp_path / "other" / "copy.yaml") == loaded


def test_naca_designations_with_leading_zero_are_strings() -> None:
    foil = fcase.build_foil(fcase.FoilCase(name="n12", naca="0012"))

    assert foil.max_thickness == pytest.approx(0.12, abs=1e-3)
    with pytest.raises(fcase.CaseError, match=r"^foil\.naca: expected a 4- or 5-digit NACA designation"):
        fcase.build_foil(fcase.FoilCase(name="bad", naca="12a"))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: d["plane"]["wings"][0]["sections"][1].update(chord="wide"),
            r"^plane\.wings\[0\]\.sections\[1\]\.chord: expected a number",
        ),
        (lambda d: d["plane"]["wings"][0].update(span=2.0), r"^plane\.wings\[0\]: unknown field\(s\) span"),
        (
            lambda d: d["plane"]["wings"][0]["sections"][0].pop("foil"),
            r"^plane\.wings\[0\]\.sections\[0\]: missing field\(s\) foil",
        ),
        (lambda d: d["polars"][0].update(type="t1"), r"^polars\[0\]\.type: polar type must be one of fixed_speed"),
        (lambda d: d["polars"][0].update(method="lattice"), r"^polars\[0\]\.method: expected one of vlm1"),
        (lambda d: d["plane"]["wings"][0]["sections"][0].update(ny=7.5), r"sections\[0\]\.ny: expected an integer"),
        (
            lambda d: d["plane"]["point_masses"][0].update(position=[0.2, 0.0]),
            r"point_masses\[0\]\.position: expected a list of 3",
        ),
        (lambda d: d["polars"][0].pop("type"), r"^polars\[0\]\.type: polar type must be one of"),
        (lambda d: d["polars"][0].update(velocity=10**400), r"^polars\[0\]\.velocity: expected a finite number"),
    ],
)
def test_invalid_fields_are_reported_with_their_path(change: object, message: str) -> None:
    data = case_data()
    change(data)  # type: ignore[operator]

    with pytest.raises(fcase.CaseError, match=message):
        fcase.case_from_dict(data)


def test_build_errors_are_reported_with_their_path() -> None:
    data = case_data()
    data["plane"]["wings"][0]["sections"][2]["foil"] = "NACA 9999"  # type: ignore[index]
    with pytest.raises(
        fcase.CaseError, match=r"^plane\.wings\[0\]\.sections\[2\]\.foil: unknown foil 'NACA 9999', known: NACA 0010"
    ):
        fcase.build_case(fcase.case_from_dict(data))

    flow5.reset()
    data = case_data()
    data["polars"][1]["controls"] = ["pitch", "yaw"]  # type: ignore[index]
    with pytest.raises(fcase.CaseError, match=r"^polars\[1\]\.controls\[1\]: unknown mix 'yaw'"):
        fcase.build_case(fcase.case_from_dict(data))

    flow5.reset()
    data = case_data()
    data["polars"][0]["flaps"] = {"elevon": 2.0}  # type: ignore[index]
    with pytest.raises(fcase.CaseError, match=r"^polars\[0\]: unknown flap 'elevon'"):
        fcase.build_case(fcase.case_from_dict(data))

    flow5.reset()
    data = case_data()
    data["foils"].append(dict(data["foils"][0]))  # type: ignore[union-attr, index]
    with pytest.raises(fcase.CaseError, match=r"^foils\[2\]\.name: 'NACA 0010' is used twice"):
        fcase.build_case(fcase.case_from_dict(data))

    with pytest.raises(fcase.CaseError, match=r"^foils\[0\]: give exactly one of naca or dat"):
        fcase.build_foil(fcase.FoilCase(name="x"), "foils[0]")


def test_yaml_parse_errors_name_the_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text("foils: [\n", encoding="utf-8")

    with pytest.raises(fcase.CaseError, match="broken.yaml: invalid YAML"):
        fcase.load_case(path)


def field_defaults(cls: type) -> dict[str, object]:
    defaults: dict[str, object] = {}
    for f in dataclasses.fields(cls):
        if f.default is not dataclasses.MISSING:
            defaults[f.name] = f.default
        elif f.default_factory is not dataclasses.MISSING:
            defaults[f.name] = f.default_factory()
    return defaults


API_PAIRS = [(c, c.SPEC) for c in fcase.POLAR_CASES.values() if c is not fcase.XmlPolarCase] + [
    (fcase.SectionCase, flow5.Section),
    (fcase.WingCase, flow5.WingSpec),
    (fcase.PointMassCase, flow5.PointMass),
    (fcase.InertiaCase, flow5.Inertia),
]


@pytest.mark.parametrize(("case_class", "api_class"), API_PAIRS)
def test_case_classes_have_the_fields_and_defaults_of_their_api_class(case_class: type, api_class: type) -> None:
    case_only = {"name", "type"} if issubclass(case_class, fcase.PolarCaseOptions) else set()
    api_defaults = field_defaults(api_class)

    assert {f.name for f in dataclasses.fields(case_class)} - case_only == {f.name for f in dataclasses.fields(api_class)}
    for name, default in field_defaults(case_class).items():
        assert name in case_only or default == api_defaults[name], name


def test_case_classes_give_a_pydantic_schema_and_validate_like_the_reader() -> None:
    adapter = pydantic.TypeAdapter(fcase.Case)
    data = case_data()
    polar_schema = adapter.json_schema()["$defs"]["FixedSpeedPolarCase"]

    assert "type" in polar_schema["required"]
    assert adapter.validate_python(data) == fcase.case_from_dict(data)
    data["polars"][0]["velocty"] = 15.0  # type: ignore[index]
    with pytest.raises(pydantic.ValidationError):
        adapter.validate_python(data)
    with pytest.raises(fcase.CaseError):
        fcase.case_from_dict(data)


def test_failed_later_deflections_are_collected() -> None:
    case = fcase.load_case(CASE_FILE)
    plane = fcase.build_case(dataclasses.replace(case, polars=())).plane
    assert plane is not None
    flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=15.0), "flap sweep +4")
    sweep = flow5.sweep_flaps(plane, flow5.FixedSpeedPolar(velocity=15.0), [0.0, 4.0], [2.0], {LEFT: 1.0, RIGHT: 1.0})

    assert sweep.deflections == (0.0,)
    assert [(failure.deflection, "already has a polar" in failure.error) for failure in sweep.failed] == [(4.0, True)]
    with pytest.raises(ValueError, match="already has a polar"):
        flow5.sweep_flaps(plane, flow5.FixedSpeedPolar(velocity=15.0), [4.0], [2.0], {LEFT: 1.0})
