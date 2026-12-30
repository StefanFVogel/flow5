"""Foil polars of types 1-4 and 6, checked against the C++ example API_examples/XFoilPolarTypes."""

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

import flow5
from flow5._core import make_foil_polar
from flow5.foil_polars import FoilPolarSpec

REFERENCE_CSV = Path(__file__).parent / "reference" / "xfoil_polar_types.csv"

FOIL_NAME = "NACA 2410 flap"
NACA_DIGITS = 2410
PANELS = 200
HINGE = (0.75, 0.5)
REFERENCE_DIGITS_TOLERANCE = 1e-8  # the reference prints 9 significant digits
ABSOLUTE_TOLERANCE = 1e-12
TYPE6_TOO_MANY_ANGLES = (-50.0, 50.0, 0.5)

CSV_COLUMN_TO_KEY = {
    "alpha": "alpha",
    "Re": "reynolds",
    "ctrl": "control",
    "CL": "cl",
    "CD": "cd",
    "Cm": "cm",
    "Chinge": "hinge_moment",
}


@dataclass(frozen=True)
class PolarCase:
    """One polar of the C++ example: description, ranges and sequence."""

    spec: FoilPolarSpec
    ranges: list[tuple[float, float, float]]
    cl_sequence: bool = False


CASES = {
    "T1 flap": PolarCase(flow5.FoilFixedSpeedPolar(reynolds=2.0e5, flap_angle=5.0), [(0.0, 6.0, 2.0)]),
    "T1 CL": PolarCase(flow5.FoilFixedSpeedPolar(reynolds=2.0e5), [(0.3, 0.9, 0.2)], cl_sequence=True),
    "T2": PolarCase(flow5.FoilFixedLiftPolar(reynolds=1.0e5), [(2.0, 8.0, 2.0)]),
    "T3": PolarCase(flow5.FoilRubberChordPolar(reynolds=1.0e5), [(2.0, 8.0, 2.0)]),
    "T4": PolarCase(flow5.FoilFixedAlphaPolar(alpha=3.0, flap_angle=-2.0), [(1.0e5, 4.0e5, 1.0e5)]),
    "T6": PolarCase(flow5.FoilControlPolar(reynolds=2.0e5, alpha=2.0), [(-4.0, 4.0, 2.0)]),
}


def load_reference(polar_name: str) -> dict[str, np.ndarray]:
    """Columns of one polar in the C++ reference table."""
    with REFERENCE_CSV.open(newline="") as stream:
        rows = [row for row in csv.DictReader(stream) if row["polar"] == polar_name]
    return {key: np.array([float(row[column]) for row in rows]) for column, key in CSV_COLUMN_TO_KEY.items()}


def flapped_foil() -> flow5.Foil:
    """The foil of the C++ example: NACA 2410 with a trailing-edge flap hinge at 75 % chord."""
    foil = flow5.Foil.naca(NACA_DIGITS, panels=PANELS, name=FOIL_NAME)
    foil.set_te_flap(*HINGE)
    return foil


@pytest.mark.parametrize("polar_name", CASES)
def test_polar_matches_cpp_example(polar_name: str) -> None:
    case = CASES[polar_name]
    polar = flow5.create_foil_polar(flapped_foil(), case.spec, polar_name)

    results = flow5.run_foil(polar, case.ranges, cl_sequence=case.cl_sequence)

    reference = load_reference(polar_name)
    assert results.table["alpha"].shape == reference["alpha"].shape
    for key, values in reference.items():
        np.testing.assert_allclose(
            results.table[key], values, rtol=REFERENCE_DIGITS_TOLERANCE, atol=ABSOLUTE_TOLERANCE, err_msg=key
        )
    assert results.log


@pytest.mark.parametrize("cl_sequence", [False, True])
def test_fixed_flap_points_store_the_flap_angle_as_control(cl_sequence: bool) -> None:
    flap_angle = 5.0
    polar = flow5.create_foil_polar(
        flapped_foil(), flow5.FoilFixedSpeedPolar(reynolds=2.0e5, flap_angle=flap_angle), "T1 flap"
    )
    ranges = [(0.3, 0.9, 0.2)] if cl_sequence else [(0.0, 6.0, 2.0)]

    results = flow5.run_foil(polar, ranges, cl_sequence=cl_sequence)

    assert results.table["control"].size > 0
    np.testing.assert_array_equal(results.table["control"], flap_angle)


def test_polar_properties() -> None:
    foil = flapped_foil()
    control = flow5.create_foil_polar(foil, flow5.FoilControlPolar(reynolds=2.0e5, alpha=2.0), "T6")
    fixed_alpha = flow5.create_foil_polar(foil, flow5.FoilFixedAlphaPolar(alpha=3.0, flap_angle=-2.0), "T4")

    assert (control.type, control.reynolds, control.alpha, control.flap_angle) == (6, 2.0e5, 2.0, 0.0)
    assert (fixed_alpha.type, fixed_alpha.alpha, fixed_alpha.flap_angle) == (4, 3.0, -2.0)
    assert flow5.Polar.fixed_speed(foil, "T1", reynolds=1.0e5).type == 1


def test_rerun_replaces_points_and_descending_ranges_match() -> None:
    case = CASES["T4"]
    polar = flow5.create_foil_polar(flapped_foil(), case.spec, "T4")
    descending = [(end, start, step) for start, end, step in case.ranges]

    flow5.run_foil(polar, descending)
    results = flow5.run_foil(polar, case.ranges)

    reference = load_reference("T4")
    assert polar.size == reference["reynolds"].size
    np.testing.assert_allclose(results.table["cl"], reference["cl"], rtol=REFERENCE_DIGITS_TOLERANCE)


def test_failed_points_warn() -> None:
    polar = flow5.create_foil_polar(flapped_foil(), flow5.FoilFixedLiftPolar(reynolds=1.0e5, mach=0.5), "T2 M")

    with pytest.warns(flow5.MissingPointsWarning, match="T2 M"):
        results = flow5.run_foil(polar, [(-4.0, 4.0, 2.0)])
    assert results.log


def test_raw_binding_rejects_values_the_type_ignores() -> None:
    foil = flapped_foil()

    with pytest.raises(ValueError, match="pass reynolds = 0"):
        make_foil_polar(foil, "T4", 4, 1.0e5, 0.0, 0.0, 9.0, 1.0, 1.0, 0.0)
    with pytest.raises(ValueError, match="pass flap_angle = 0"):
        make_foil_polar(foil, "T6", 6, 1.0e5, 0.0, 0.0, 9.0, 1.0, 1.0, 5.0)


def test_results_dataframe() -> None:
    polar = flow5.create_foil_polar(flapped_foil(), flow5.FoilFixedSpeedPolar(reynolds=2.0e5), "T1")
    results = flow5.run_foil(polar, [(0.0, 2.0, 1.0)])

    pandas = pytest.importorskip("pandas")
    frame = results.to_dataframe()
    assert isinstance(frame, pandas.DataFrame)
    assert pandas.DataFrame(results.table).equals(frame)
    assert list(results.table["alpha"]) == [0.0, 1.0, 2.0]


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (flow5.FoilFixedSpeedPolar(reynolds=0.0), "reynolds must be"),
        (flow5.FoilControlPolar(reynolds=-1.0, alpha=0.0), "reynolds must be"),
        (flow5.FoilFixedAlphaPolar(alpha=float("nan")), "alpha must be"),
        (flow5.FoilControlPolar(reynolds=1.0e5, alpha=91.0), "alpha must be"),
        (flow5.FoilFixedLiftPolar(reynolds=1.0e5, mach=1.0), "mach must be"),
        (flow5.FoilFixedSpeedPolar(reynolds=1.0e5, ncrit=0.0), "ncrit must be"),
        (flow5.FoilFixedSpeedPolar(reynolds=1.0e5, xtr_top=1.5), "transition"),
    ],
)
def test_invalid_polar_is_rejected(spec: FoilPolarSpec, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        flow5.create_foil_polar(flapped_foil(), spec, "invalid")


def test_base_description_is_rejected() -> None:
    with pytest.raises(TypeError, match="foil polar types"):
        flow5.create_foil_polar(flapped_foil(), FoilPolarSpec(), "base")


def test_duplicate_polar_name_is_rejected() -> None:
    foil = flapped_foil()
    flow5.create_foil_polar(foil, flow5.FoilFixedSpeedPolar(reynolds=1.0e5), "T1")

    with pytest.raises(ValueError, match="already has a polar"):
        flow5.create_foil_polar(foil, flow5.FoilFixedAlphaPolar(alpha=0.0), "T1")


@pytest.mark.parametrize(
    ("spec", "ranges", "cl_sequence", "message"),
    [
        (flow5.FoilFixedAlphaPolar(alpha=0.0), [(1.0e5, 2.0e5, 1.0e5)], True, "CL sequence"),
        (flow5.FoilControlPolar(reynolds=1.0e5, alpha=0.0), [(-2.0, 2.0, 1.0)], True, "CL sequence"),
        (flow5.FoilFixedAlphaPolar(alpha=0.0), [(0.0, 2.0e5, 1.0e5)], False, "Reynolds"),
        (flow5.FoilFixedAlphaPolar(alpha=0.0), [(1.0e5, 1.0e5, 1.0e-6)], False, "step >= 1"),
        (flow5.FoilControlPolar(reynolds=1.0e5, alpha=0.0), [TYPE6_TOO_MANY_ANGLES], False, "at most"),
        (flow5.FoilFixedSpeedPolar(reynolds=1.0e5), [(0.0, 2.0, 0.0)], False, "step"),
        (flow5.FoilFixedSpeedPolar(reynolds=1.0e5), [], False, "at least one"),
    ],
)
def test_invalid_run_is_rejected(
    spec: FoilPolarSpec, ranges: list[tuple[float, float, float]], cl_sequence: bool, message: str
) -> None:
    polar = flow5.create_foil_polar(flapped_foil(), spec, "polar")

    with pytest.raises(ValueError, match=message):
        flow5.run_foil(polar, ranges, cl_sequence=cl_sequence)
    assert polar.size == 0


@pytest.mark.parametrize(
    "spec",
    [flow5.FoilControlPolar(reynolds=1.0e5, alpha=0.0), flow5.FoilFixedSpeedPolar(reynolds=1.0e5, flap_angle=3.0)],
)
def test_flap_needs_a_hinge(spec: FoilPolarSpec) -> None:
    polar = flow5.create_foil_polar(flow5.Foil.naca(NACA_DIGITS), spec, "polar")

    with pytest.raises(ValueError, match="no trailing-edge flap"):
        flow5.run_foil(polar, [(0.0, 2.0, 1.0)])
