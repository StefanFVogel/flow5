"""The example notebook runs top to bottom and reproduces the FlyingWingFlaps reference values."""

import json
import runpy
from pathlib import Path

import pytest
from test_analysis import printed_tolerance
from test_flight_state import REFERENCE_ALPHA, REFERENCE_VELOCITY

import flow5

NOTEBOOK = Path(__file__).parents[1] / "examples" / "flying_wing_flaps.ipynb"
TRIM_TABLE_REFERENCE_CONTROL = -3.0
TARGET_VELOCITY = 9.0


def run_notebook(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    monkeypatch.chdir(workdir)
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    script = workdir / "notebook.py"
    script.write_text("\n\n".join("".join(cell["source"]) for cell in cells if cell["cell_type"] == "code"))
    return runpy.run_path(str(script))


def test_notebook_reproduces_the_cpp_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    namespace = run_notebook(tmp_path, monkeypatch)
    trim_table = namespace["trim_table"]
    state = namespace["state"]
    assert isinstance(trim_table, flow5.PlaneResults)
    assert isinstance(state, flow5.FlightState)

    reference = next(opp for opp in trim_table.points if opp.ctrl == TRIM_TABLE_REFERENCE_CONTROL)
    assert reference.alpha == pytest.approx(float(REFERENCE_ALPHA), abs=printed_tolerance(REFERENCE_ALPHA))
    assert reference.velocity == pytest.approx(float(REFERENCE_VELOCITY), abs=printed_tolerance(REFERENCE_VELOCITY))
    assert state.velocity == pytest.approx(TARGET_VELOCITY, rel=1e-3)
    assert (tmp_path / "flying_wing_flaps.fl5").is_file()
