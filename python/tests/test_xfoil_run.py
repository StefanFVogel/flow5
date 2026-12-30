"""Python port of API_examples/XFoilRun, checked against the C++ example's polar output."""

import csv
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

import flow5

REFERENCE_CSV = Path(__file__).parent / "reference" / "xfoilrun_polar.csv"

XFOILRUN_NACA_DIGITS = 2410
XFOILRUN_PANELS = 200
XFOILRUN_REYNOLDS = 1.0e5
XFOILRUN_NCRIT = 9.0
XFOILRUN_ALPHA_RANGES = [(0.0, 11.0, 1.0), (0.0, -7.0, 1.0)]
XFOILRUN_UNCONVERGED_ALPHAS = (-5.0, -6.0)

SMALL_THREAD_STACK_BYTES = 1024 * 1024
LONG_SWEEP = [(-10.0, 15.0, 0.25)]
XFOIL_MAX_NODES = 300
ROUNDING_EPSILON = 1e-12

CSV_COLUMN_TO_KEY = {
    "alpha": "alpha",
    "CL": "cl",
    "CD": "cd",
    "CDp": "cdp",
    "Cm": "cm",
    "Top Xtr": "xtr_top",
    "Bot Xtr": "xtr_bot",
    "Cpmin": "cpmin",
    "Chinge": "hinge_moment",
    "XCp": "xcp",
}


@dataclass(frozen=True, slots=True)
class ReferenceColumn:
    """Values of one CSV column and the rounding tolerance implied by their printed decimals."""

    values: np.ndarray
    tolerance: np.ndarray


def _rounding_tolerance(text: str) -> float:
    decimals = len(text.partition(".")[2])
    return 0.5 * 10.0**-decimals + ROUNDING_EPSILON


def load_reference() -> dict[str, ReferenceColumn]:
    """Read the C++ reference polar; the tolerance per value is half a unit of its last printed digit."""
    with REFERENCE_CSV.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    return {
        key: ReferenceColumn(
            values=np.array([float(row[column]) for row in rows]),
            tolerance=np.array([_rounding_tolerance(row[column]) for row in rows]),
        )
        for column, key in CSV_COLUMN_TO_KEY.items()
    }


def run_xfoilrun_equivalent() -> flow5.Polar:
    """Reproduce the XFoilRun example: NACA 2410, type-1 polar at Re=1e5, two alpha sweeps."""
    foil = flow5.Foil.naca(XFOILRUN_NACA_DIGITS, panels=XFOILRUN_PANELS, name="NACA 2410")
    polar = flow5.Polar.fixed_speed(foil, "T1 test polar", reynolds=XFOILRUN_REYNOLDS, ncrit=XFOILRUN_NCRIT)
    flow5.run_xfoil(polar, XFOILRUN_ALPHA_RANGES)
    return polar


def test_polar_matches_cpp_example() -> None:
    reference = load_reference()
    polar = run_xfoilrun_equivalent()
    data = polar.data()

    assert data["alpha"].shape == reference["alpha"].values.shape
    assert not set(XFOILRUN_UNCONVERGED_ALPHAS) & set(data["alpha"])
    for key, column in reference.items():
        deviation = np.abs(data[key] - column.values)
        assert np.all(deviation <= column.tolerance), f"{key}: max deviation {deviation.max():.3g}"
    assert "alpha,CL,CD" in polar.export_csv()


def test_run_in_small_stack_thread_locks_database() -> None:
    foil = flow5.Foil.naca(XFOILRUN_NACA_DIGITS, panels=XFOILRUN_PANELS)
    polar = flow5.Polar.fixed_speed(foil, "T1", reynolds=XFOILRUN_REYNOLDS)
    errors: list[Exception] = []
    blocked_messages: list[str] = []

    def analyse() -> None:
        try:
            flow5.run_xfoil(polar, LONG_SWEEP)
        except Exception as error:  # noqa: BLE001 - reported through the assertion in the main thread
            errors.append(error)

    previous_stack_size = threading.stack_size(SMALL_THREAD_STACK_BYTES)
    try:
        worker = threading.Thread(target=analyse)
        worker.start()
    finally:
        threading.stack_size(previous_stack_size)
    while worker.is_alive() and not blocked_messages:
        try:
            _ = foil.name
        except RuntimeError as error:
            blocked_messages.append(str(error))
    worker.join()

    assert not errors
    assert blocked_messages and "locked" in blocked_messages[0]
    assert polar.size > 0


def test_naca_foil_geometry() -> None:
    foil = flow5.Foil.naca(XFOILRUN_NACA_DIGITS, panels=XFOILRUN_PANELS)

    assert foil.name == "NACA 2410"
    assert foil.coordinates.shape[1] == 2
    assert foil.max_thickness == pytest.approx(0.10, abs=1e-3)
    assert flow5.foil_names() == ["NACA 2410"]


def test_dat_file_round_trip(tmp_path: Path) -> None:
    source = flow5.Foil.naca(XFOILRUN_NACA_DIGITS, panels=XFOILRUN_PANELS)
    dat_file = tmp_path / "naca2410.dat"
    lines = ["NACA2410 from dat"] + [f"{x:.8f} {y:.8f}" for x, y in source.coordinates]
    dat_file.write_text("\n".join(lines) + "\n")

    loaded = flow5.Foil.from_dat(str(dat_file))
    renamed = flow5.Foil.from_dat(str(dat_file), name="renamed")

    assert loaded.name == "NACA2410 from dat"
    assert renamed.name == "renamed"
    np.testing.assert_allclose(loaded.coordinates, source.coordinates, atol=1e-6)


def coordinate_lines(points: np.ndarray) -> list[str]:
    """One 'x y' line per point, as in a .dat file."""
    return [f"{x:.8f} {y:.8f}" for x, y in points]


def test_clockwise_dat_file_is_reversed(tmp_path: Path) -> None:
    source = flow5.Foil.naca(XFOILRUN_NACA_DIGITS, panels=XFOILRUN_PANELS)
    dat_file = tmp_path / "clockwise.dat"
    dat_file.write_text("\n".join(["clockwise", *coordinate_lines(source.coordinates[::-1])]) + "\n")

    loaded = flow5.Foil.from_dat(str(dat_file))

    np.testing.assert_allclose(loaded.coordinates, source.coordinates, atol=1e-6)


def test_lednicer_dat_file_is_read_as_one_contour(tmp_path: Path) -> None:
    source = flow5.Foil.naca(XFOILRUN_NACA_DIGITS, panels=XFOILRUN_PANELS)
    leading_edge = int(np.argmin(source.coordinates[:, 0]))
    upper = source.coordinates[: leading_edge + 1][::-1]
    lower = source.coordinates[leading_edge:]
    lines = ["lednicer", f"{len(upper)}. {len(lower)}.", "", *coordinate_lines(upper), "", *coordinate_lines(lower)]
    dat_file = tmp_path / "lednicer.dat"
    dat_file.write_text("\n".join(lines) + "\n")

    loaded = flow5.Foil.from_dat(str(dat_file))

    assert loaded.name == "lednicer"
    np.testing.assert_allclose(loaded.coordinates, source.coordinates, atol=1e-6)


def test_lednicer_dat_file_with_wrong_point_counts_is_rejected(tmp_path: Path) -> None:
    dat_file = tmp_path / "lednicer.dat"
    dat_file.write_text("lednicer\n3. 3.\n0 0\n0.5 0.05\n1 0\n0 0\n0.5 -0.05\n")

    with pytest.raises(ValueError, match="cannot read"):
        flow5.Foil.from_dat(str(dat_file))


def test_dat_file_beyond_xfoil_node_limit_is_rejected(tmp_path: Path) -> None:
    x = np.linspace(1.0, 0.0, XFOIL_MAX_NODES)
    lines = ["too fine"] + [f"{xi:.6f} 0.05" for xi in x] + [f"{xi:.6f} -0.05" for xi in x[::-1]]
    dat_file = tmp_path / "too_fine.dat"
    dat_file.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError, match="nodes"):
        flow5.Foil.from_dat(str(dat_file))


def test_missing_dat_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not found"):
        flow5.Foil.from_dat(str(tmp_path / "missing.dat"))


def test_duplicate_foil_name_is_rejected() -> None:
    flow5.Foil.naca(XFOILRUN_NACA_DIGITS)

    with pytest.raises(ValueError, match="already exists"):
        flow5.Foil.naca(XFOILRUN_NACA_DIGITS)


def test_duplicate_polar_name_is_rejected() -> None:
    foil = flow5.Foil.naca(XFOILRUN_NACA_DIGITS)
    flow5.Polar.fixed_speed(foil, "T1", reynolds=XFOILRUN_REYNOLDS)

    with pytest.raises(ValueError, match="already has a polar"):
        flow5.Polar.fixed_speed(foil, "T1", reynolds=XFOILRUN_REYNOLDS)


@pytest.mark.parametrize("panels", [0, 1000])
def test_naca_panel_limits_are_enforced(panels: int) -> None:
    with pytest.raises(ValueError, match="panels"):
        flow5.Foil.naca(XFOILRUN_NACA_DIGITS, panels=panels)


def test_handles_are_invalid_after_reset() -> None:
    foil = flow5.Foil.naca(XFOILRUN_NACA_DIGITS)
    polar = flow5.Polar.fixed_speed(foil, "T1", reynolds=XFOILRUN_REYNOLDS)

    flow5.reset()

    with pytest.raises(RuntimeError, match="no longer exists"):
        _ = foil.name
    with pytest.raises(RuntimeError, match="no longer exists"):
        polar.data()


@pytest.mark.parametrize(
    "alpha_range",
    [(0.0, 5.0, 0.0), (0.0, 1.0e4, 1.0), (0.0, float("nan"), 1.0)],
)
def test_invalid_alpha_ranges_are_rejected(alpha_range: tuple[float, float, float]) -> None:
    foil = flow5.Foil.naca(XFOILRUN_NACA_DIGITS)
    polar = flow5.Polar.fixed_speed(foil, "T1", reynolds=XFOILRUN_REYNOLDS)

    with pytest.raises(ValueError):
        flow5.run_xfoil(polar, [alpha_range])
