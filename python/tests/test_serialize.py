"""Results as JSON-ready dicts, CSV and compact summaries (#6, shared with the MCP server #7)."""

import csv
import io
import json
import math

import pytest
from test_analysis import PITCH, ROLL, symmetric
from test_geometry import build_flying_wing
from test_plane_run import make_flying_wing

import flow5
from flow5 import serialize

ALPHAS = [0.0, 2.0, 4.0]


@pytest.fixture
def plane() -> flow5.Plane:
    make_flying_wing()
    return build_flying_wing()


def test_results_table_has_all_columns_and_named_hinge_moments(plane: flow5.Plane) -> None:
    results = flow5.run(
        plane, flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=15.0, flaps=symmetric(2.0)), "T1"), ALPHAS
    )
    names = [flap.name for flap in plane.flaps]
    table = serialize.results_table(results, names)

    assert list(table)[:3] == ["alpha", "beta", "phi"]
    assert table["alpha"] == ALPHAS
    assert table["hinge_moment_Main wing_flap_1"] == [opp.flap_moments[0][0] for opp in results.points]
    assert "hinge_moment_1" in serialize.results_table(results)


def test_results_dict_is_json_and_csv_matches(plane: flow5.Plane) -> None:
    results = flow5.run(plane, flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=15.0), "T1"), ALPHAS)
    data = json.loads(json.dumps(serialize.results_to_dict(results), allow_nan=False))
    rows = list(csv.DictReader(io.StringIO(serialize.results_to_csv(results))))

    assert "stability" not in data
    assert [row["cl"] for row in data["rows"]] == [float(row["cl"]) for row in rows]


def test_results_dict_carries_the_core_warnings_only_if_any() -> None:
    issues = "Initializing task\n   Error generating the operating point... discarding\n\nDone plane task.\n"

    assert "warnings" not in serialize.results_to_dict(flow5.PlaneResults((), "Done plane task.\n"))
    assert serialize.results_to_dict(flow5.PlaneResults((), issues)).get("warnings") == [
        "Error generating the operating point... discarding"
    ]


def test_stability_results_and_flight_state_are_json(plane: flow5.Plane) -> None:
    t7 = flow5.create_polar(plane, flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH, ROLL]), "T7")
    data = serialize.results_to_dict(flow5.run(plane, t7, [-3.0]))
    state = serialize.flight_state_to_dict(flow5.trimmed_state(plane, t7, -3.0))
    text = json.dumps({"results": data, "state": state}, allow_nan=False)

    point = data.get("stability", [None])[0]
    trimmed = state.get("stability")
    assert point is not None and trimmed is not None
    assert len(point["eigenvalues"]) == 8
    assert set(point["control_derivatives"]) == {"pitch", "roll"}
    assert state["flaps"] == {"Main wing_flap_1": -3.0, "Main wing_flap_2": -3.0}
    assert trimmed["eigenvalues"][0] == [pytest.approx(z) for z in point["eigenvalues"][0]]
    assert "NaN" not in text


def test_time_response_columns(plane: flow5.Plane) -> None:
    t7 = flow5.create_polar(plane, flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH]), "T7")
    response = flow5.trimmed_state(plane, t7, -3.0).forced_response({"pitch": [(0, 0), (0.5, 1), (1, 0)]}, 1.0, 0.1)
    data = serialize.time_response_to_dict(response)

    assert data["longitudinal"] is True
    assert list(data["columns"]) == ["time", "u", "w", "q", "theta"]
    assert data["columns"]["q"] == list(response["q"])


def test_non_finite_values_become_none() -> None:
    assert serialize.json_number(math.nan) is None and serialize.json_number(math.inf) is None
    assert serialize.table_to_csv({"a": [1.0, None], "b": [2.0, 3.0]}) == "a,b\n1.0,2.0\n,3.0\n"


def test_summary_keeps_first_and_last_rows_and_rounds() -> None:
    table = {"x": [float(i) for i in range(100)], "y": [1.0 / (i + 1) for i in range(100)]}
    summary = serialize.summarize(table, columns=["y"], max_rows=5, significant_digits=3)

    assert summary["total_rows"] == 100 and summary["omitted_rows"] == 95
    assert summary["rows"][0] == [1.0] and summary["rows"][-1] == [0.01]
    assert summary["rows"][1] == [0.0385]
    assert summary["ranges"] == {"y": [0.01, 1.0]}
    with pytest.raises(ValueError, match="unknown column"):
        serialize.summarize(table, columns=["z"])


def test_flap_names_must_match_the_flaps(plane: flow5.Plane) -> None:
    results = flow5.run(plane, flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=15.0), "T1"), [2.0])

    with pytest.raises(ValueError, match="1 flap names given for 2 flaps"):
        serialize.results_table(results, ["Main wing_flap_1"])
