"""flow5 command line: the FlyingWingFlaps sweep as a one-liner, analyze, trim, convert, foil polar, exit codes."""

import argparse
import csv
import io
import json
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
from test_case import CASE_FILE, TRIM_ALPHA, TRIM_CONTROL, TRIM_VELOCITY, assert_row_matches
from test_case_export import RESULT_TOLERANCE
from test_plane_run import DATA, ELEVON_ANGLES, FLYING_WING_REFERENCE_DECIMALS, REFERENCE, ROUNDING_EPSILON, read_csv

from flow5 import case as fcase
from flow5.analysis import MissingPointsWarning
from flow5.cli import ExitCode, main, run_command
from flow5.cli.value_lists import parse_bracket, parse_gain, parse_range, parse_values

CASE = str(CASE_FILE)
TRIM_DECIMALS = 3
CONTROL_TOLERANCE = 1e-3  # trim stops within its default control tolerance
SUBPROCESS_TIMEOUT = 300  # seconds


def flow5(*args: str) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    code = main(list(args), stdout, stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def test_flap_sweep_one_liner_writes_the_cpp_reference_as_csv(tmp_path: Path) -> None:
    out = tmp_path / "sweep.csv"
    command = [sys.executable, "-m", "flow5.cli", "plane", "sweep-flaps", CASE, "--mix", "pitch"]
    command += ["--deflections=-10:10:5", "--alpha=-2:8:2", "--threads", "16", "-o", str(out)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT, check=False)

    assert done.returncode == ExitCode.OK, done.stderr
    with out.open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    table = {column: [float(row[column]) if row[column] else None for row in rows] for column in rows[0]}
    reference = read_csv(REFERENCE / "flying_wing_elevons_t1.csv")
    assert len(rows) == len(reference)
    for i, row in enumerate(reference):
        assert_row_matches(table, i, row, 0.5 * 10.0**-FLYING_WING_REFERENCE_DECIMALS + ROUNDING_EPSILON)
    assert done.stdout.splitlines()[0].split() == ["deflection", "alpha", "velocity", "cl", "cd", "cm"]
    assert done.stdout.endswith(f"written to {out}\n")


def test_sweep_json_lists_the_deflections_and_gains_can_be_given_per_flap() -> None:
    code, out, _ = flow5(
        "plane", "sweep-flaps", CASE, "--gain", "Main wing_flap_1=1", "--gain", "Main wing_flap_2=1",
        "--deflections", "0,5", "--alpha", "4", "-f", "json",
    )  # fmt: skip

    data = json.loads(out)
    assert code == ExitCode.OK
    assert data["deflections"] == [0.0, 5.0] and data["missing_points"] == 0 and not data["failed"]
    assert [row["deflection"] for row in data["rows"]] == [0.0, 5.0]


def test_analyze_prints_a_table_and_writes_json(tmp_path: Path) -> None:
    code, table, _ = flow5("plane", "analyze", CASE, "--polar", "T1", "--alpha", "0:4:2")
    json_code, _, _ = flow5(
        "plane", "analyze", CASE, "--polar", "T1", "--alpha", "0:4:2", "-q", "-o", str(tmp_path / "r.json")
    )

    lines = table.splitlines()
    assert code == json_code == ExitCode.OK
    assert lines[0].split() == ["alpha", "beta", "velocity", "ctrl", "cl", "cd", "cm"] and len(lines) == 4
    rows = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["rows"]
    assert [row["alpha"] for row in rows] == [0.0, 2.0, 4.0]
    assert "hinge_moment_Main wing_flap_1" in rows[0]


def test_trim_at_a_control_value_and_for_a_target_speed() -> None:
    code, out, _ = flow5("plane", "trim", CASE, "--control", str(TRIM_CONTROL), "-f", "json")
    state = json.loads(out)
    target_code, target_out, _ = flow5(
        "plane", "trim", CASE, "--velocity", str(TRIM_VELOCITY), "--bracket=-6:0", "-f", "json"
    )

    assert code == target_code == ExitCode.OK
    assert round(state["alpha"], TRIM_DECIMALS) == TRIM_ALPHA
    assert round(state["velocity"], TRIM_DECIMALS) == TRIM_VELOCITY
    assert "stability" in state
    assert json.loads(target_out)["control"] == pytest.approx(TRIM_CONTROL, abs=10 * CONTROL_TOLERANCE)


def test_trim_without_solution_exits_with_5() -> None:
    code, _, err = flow5("plane", "trim", CASE, "--velocity", "1000", "--bracket=-1:0")

    assert code == ExitCode.NO_TRIM and err.startswith("error: ")


def test_convert_case_to_project_and_back_gives_the_same_results(tmp_path: Path) -> None:
    project, yaml_case = tmp_path / "wing.fl5", tmp_path / "out" / "wing.yaml"
    yaml_case.parent.mkdir()
    from_case = flow5("plane", "analyze", CASE, "--polar", "T1", "--alpha", "2", "-f", "json")

    assert flow5("convert", CASE, str(project))[0] == ExitCode.OK
    from_project = flow5("plane", "analyze", str(project), "--polar", "T1", "--alpha", "2", "-f", "json")
    assert flow5("convert", str(project), str(yaml_case))[0] == ExitCode.OK
    assert flow5("convert", CASE, str(project))[0] == ExitCode.USAGE_ERROR  # exists, no --overwrite

    project_row, case_row = json.loads(from_project[1])["rows"][0], json.loads(from_case[1])["rows"][0]
    assert project_row == pytest.approx(case_row, rel=RESULT_TOLERANCE, abs=ROUNDING_EPSILON)
    assert sorted(p.name for p in yaml_case.parent.iterdir()) == ["NACA 0010 elevon.dat", "NACA 0010.dat", "wing.yaml"]
    assert "dat: NACA 0010.dat" in yaml_case.read_text(encoding="utf-8")
    sweep = flow5(
        "plane", "sweep-flaps", str(project), "--mix", "pitch", "--deflections", "0", "--alpha", "2", "-f", "json"
    )
    assert sweep[0] == ExitCode.OK, sweep[2]
    dat_polar = flow5("foil", "polar", str(yaml_case.parent / "NACA 0010.dat"), "--re", "2e5", "--cl", "0:0.4:0.2")
    assert dat_polar[0] == ExitCode.OK, dat_polar[2]


def test_convert_case_to_explicit_case_keeps_its_mixes(tmp_path: Path) -> None:
    converted = tmp_path / "wing.json"
    with_xml = tmp_path / "xml_polar.json"
    data = fcase.case_to_dict(fcase.load_case(CASE_FILE))
    data["polars"] = [{"name": "T1 xml", "type": "xml", "xml": str(DATA / "flying_wing_t1.xml")}]  # type: ignore[index]
    with_xml.write_text(json.dumps(data), encoding="utf-8")

    assert flow5("convert", str(with_xml), str(converted))[0] == ExitCode.OK
    exported = fcase.load_case(converted)
    assert [mix.name for mix in exported.mixes] == ["pitch", "roll"]
    assert exported.polars[0].type == "fixed_speed"
    for source in (with_xml, converted):
        code, out, err = flow5(
            "plane", "sweep-flaps", str(source), "--mix", "pitch", "--deflections", "0,5", "--alpha", "4", "-f", "json"
        )
        assert code == ExitCode.OK, err
        assert json.loads(out)["deflections"] == [0.0, 5.0]


def test_points_without_trim_exit_with_4_and_the_rest_is_written(tmp_path: Path) -> None:
    out = tmp_path / "t7.csv"
    code, _, err = flow5("plane", "analyze", CASE, "--polar", "T7", "--values", f"{TRIM_CONTROL},5", "-o", str(out))

    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert code == ExitCode.MISSING_POINTS and "warning: " in err
    assert [float(row["ctrl"]) for row in rows] == [TRIM_CONTROL]


def test_foil_polar_of_a_case_foil() -> None:
    code, out, _ = flow5("foil", "polar", CASE, "--foil", "NACA 0010", "--re", "2e5", "--alpha", "0:4:2", "-f", "csv")

    rows = list(csv.DictReader(io.StringIO(out)))
    assert code == ExitCode.OK
    assert [float(row["alpha"]) for row in rows] == [0.0, 2.0, 4.0]
    assert float(rows[0]["cl"]) == pytest.approx(0.0, abs=1e-3) and float(rows[2]["cl"]) > 0.3


@pytest.mark.parametrize(
    ("args", "code", "message"),
    [
        (["plane", "analyze", "missing.yaml", "--alpha", "2"], ExitCode.INPUT_ERROR, "no such file"),
        (["plane", "analyze", CASE, "--alpha", "2"], ExitCode.USAGE_ERROR, "--polar: choose a polar"),
        (["plane", "analyze", CASE, "--polar", "X", "--alpha", "2"], ExitCode.USAGE_ERROR, "no polar 'X'"),
        (["plane", "trim", CASE, "--polar", "T1", "--control", "0"], ExitCode.USAGE_ERROR, "trim needs a polar of type T7"),
        (["plane", "trim", CASE, "--velocity", "8"], ExitCode.USAGE_ERROR, "--bracket"),
        (["plane", "sweep-flaps", CASE, "--mix", "yaw", "--deflections", "0", "--alpha", "2"], ExitCode.USAGE_ERROR, "no mix 'yaw'"),
        (["plane", "analyze", CASE, "--polar", "T1", "--alpha", "2", "-o", "r.xlsx"], ExitCode.USAGE_ERROR, "--format"),
        (["plane", "analyze", CASE, "--polar", "T1", "--alpha", "2", "--columns", "lift"], ExitCode.USAGE_ERROR, "unknown column"),
        (["convert", CASE, "wing.xml"], ExitCode.USAGE_ERROR, "convert to"),
        (["convert", str(DATA / "flying_wing_t1.xml"), "wing.json"], ExitCode.USAGE_ERROR, "give a case file"),
        (["plane", "analyze", CASE, "--polar", "T1", "--alpha", "2", "-o", "no/dir/r.json"], ExitCode.FAILURE, "cannot write"),
        (["plane", "analyze", CASE, "--polar", "T1", "--alpha", "2", "-o", CASE], ExitCode.USAGE_ERROR, "replace the input"),
        (["plane", "trim", CASE, "--control", "-3", "--bracket=-6:0"], ExitCode.USAGE_ERROR, "not with --control"),
        (["plane", "sweep-flaps", CASE, "--gain", "Main wing_flap_1=1", "--gain", "Main wing_flap_1=2", "--deflections", "0", "--alpha", "2"], ExitCode.USAGE_ERROR, "once"),
    ],
)  # fmt: skip
def test_errors_exit_with_their_code(
    args: list[str], code: ExitCode, message: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result, _, err = flow5(*args)

    assert result == code and message in err


def test_bad_arguments_exit_with_2() -> None:
    code, _, err = flow5("plane", "analyze", CASE, "--alpha", "0:4")

    assert code == ExitCode.USAGE_ERROR and "start:end:step" in err
    assert flow5("plane", "trim", CASE)[0] == ExitCode.USAGE_ERROR
    assert flow5("plane", "trim", CASE, "--velocity", "nan", "--bracket=-6:0")[0] == ExitCode.USAGE_ERROR


def test_missing_points_exit_with_4_and_core_errors_with_1() -> None:
    def missing() -> ExitCode:
        warnings.warn("2 points missing", MissingPointsWarning, stacklevel=1)
        return ExitCode.OK

    def core_failure() -> ExitCode:
        raise RuntimeError("core failed")

    stderr = io.StringIO()
    assert run_command(missing, stderr) == ExitCode.MISSING_POINTS
    assert run_command(core_failure, stderr) == ExitCode.FAILURE
    assert stderr.getvalue() == "warning: 2 points missing\nerror: core failed\n"


def test_value_lists() -> None:
    assert parse_values("-10:10:5") == ELEVON_ANGLES
    assert parse_values("0:1:0.1")[-2:] == [0.9, 1.0]
    assert parse_values("8:2:-3") == [8.0, 5.0, 2.0]
    assert parse_values("1,2.5") == [1.0, 2.5] and parse_values("4") == [4.0]
    assert parse_range("-4:8:0.5") == (-4.0, 8.0, 0.5)
    assert parse_bracket("-6:0") == (-6.0, 0.0)
    assert parse_gain("Main wing_flap_1=-1") == ("Main wing_flap_1", -1.0)
    for parse, text in [
        (parse_values, "0:4:-1"), (parse_values, "0:1e9:1e-3"), (parse_values, "nan"), (parse_values, "a,b"),
        (parse_bracket, "0:-1"), (parse_gain, "=1"), (parse_range, "0:4"), (parse_range, "0:10:1e-6"),
    ]:  # fmt: skip
        with pytest.raises(argparse.ArgumentTypeError):
            parse(text)
