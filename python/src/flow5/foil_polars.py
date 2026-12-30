"""Foil polar descriptions for the 2D polar types (T1-T4, T6), their creation, XFoil runs and results."""

import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

import numpy as np
from numpy.typing import NDArray

from flow5._core import Foil, Polar, make_foil_polar, run_foil_polar
from flow5.analysis import DEFAULT_NCRIT, MissingPointsWarning, table_dataframe

AnalysisRange = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class FoilPolarInput:
    """Type-specific values of a foil polar as the core takes them."""

    reynolds: float = 0.0
    alpha: float = 0.0
    flap_angle: float = 0.0


@dataclass(frozen=True, kw_only=True)
class FoilPolarSpec:
    """Options shared by all foil polar types; ``xtr_top``/``xtr_bot`` are forced transitions [x/c]."""

    TYPE: ClassVar[int] = 0

    mach: float = 0.0
    ncrit: float = DEFAULT_NCRIT
    xtr_top: float = 1.0
    xtr_bot: float = 1.0

    def type_input(self) -> FoilPolarInput:
        """Type-specific values for the core; overridden by each polar type."""
        return FoilPolarInput()


@dataclass(frozen=True, kw_only=True)
class FlappedFoilPolarSpec(FoilPolarSpec):
    """Polar with a fixed trailing-edge flap angle [deg, + = trailing edge down]; needs ``Foil.set_te_flap``."""

    flap_angle: float = 0.0


@dataclass(frozen=True, kw_only=True)
class FoilFixedSpeedPolar(FlappedFoilPolarSpec):
    """Type 1: fixed Reynolds and Mach number; runs over alpha [deg] or CL."""

    TYPE: ClassVar[int] = 1

    reynolds: float

    def type_input(self) -> FoilPolarInput:
        return FoilPolarInput(reynolds=self.reynolds, flap_angle=self.flap_angle)


@dataclass(frozen=True, kw_only=True)
class FoilFixedLiftPolar(FoilFixedSpeedPolar):
    """Type 2: fixed Re.sqrt(CL) and Mach.sqrt(CL) (fixed wing loading); runs over alpha [deg] or CL.

    ``reynolds`` and ``mach`` are the values at CL = 1.
    """

    TYPE: ClassVar[int] = 2


@dataclass(frozen=True, kw_only=True)
class FoilRubberChordPolar(FoilFixedSpeedPolar):
    """Type 3: fixed Re.CL (fixed lift per span at fixed speed, variable chord); runs over alpha [deg] or CL.

    ``reynolds`` is the value at CL = 1; the Mach number is fixed.
    """

    TYPE: ClassVar[int] = 3


@dataclass(frozen=True, kw_only=True)
class FoilFixedAlphaPolar(FlappedFoilPolarSpec):
    """Type 4: fixed angle of attack [deg] and Mach number; runs over the Reynolds number."""

    TYPE: ClassVar[int] = 4

    alpha: float

    def type_input(self) -> FoilPolarInput:
        return FoilPolarInput(alpha=self.alpha, flap_angle=self.flap_angle)


@dataclass(frozen=True, kw_only=True)
class FoilControlPolar(FoilPolarSpec):
    """Type 6: fixed Reynolds number and angle of attack [deg]; runs over the trailing-edge flap angle [deg].

    Needs ``Foil.set_te_flap``; the core runs at most 100 flap angles per range.
    """

    TYPE: ClassVar[int] = 6

    reynolds: float
    alpha: float

    def type_input(self) -> FoilPolarInput:
        return FoilPolarInput(reynolds=self.reynolds, alpha=self.alpha)


def create_foil_polar(foil: Foil, spec: FoilPolarSpec, name: str) -> Polar:
    """Create a foil polar in the core from a description.

    Args:
        foil: Foil the polar belongs to.
        spec: Polar description, e.g. ``FoilFixedSpeedPolar(reynolds=2e5, flap_angle=5.0)``.
        name: Unique polar name on this foil.

    Returns:
        Handle to the new polar.

    Raises:
        TypeError: If ``spec`` is not one of the foil polar types.
        ValueError: If the description is invalid or the name is taken.
    """
    if type(spec).TYPE == 0:
        raise TypeError("use one of the foil polar types (FoilFixedSpeedPolar, ..., FoilControlPolar)")
    values = spec.type_input()
    return make_foil_polar(
        foil,
        name,
        spec.TYPE,
        values.reynolds,
        values.alpha,
        spec.mach,
        spec.ncrit,
        spec.xtr_top,
        spec.xtr_bot,
        values.flap_angle,
    )


@dataclass(frozen=True)
class FoilResults:
    """All points of a foil polar after a run, as numpy columns, and the XFoil log of the run.

    Unlike ``PlaneResults``, the table holds every point stored in the polar, including earlier runs;
    a point at the same running value replaces the earlier one.
    """

    table: dict[str, NDArray[np.float64]]
    log: str

    def to_dataframe(self) -> object:
        """The table as a pandas DataFrame; pandas is an optional dependency."""
        return table_dataframe(self.table)


def run_foil(polar: Polar, ranges: Sequence[AnalysisRange], cl_sequence: bool = False) -> FoilResults:
    """Run XFoil for a foil polar over (start, end, step) ranges of its running variable.

    The running variable is alpha [deg] for types 1-3 (CL with ``cl_sequence``), the Reynolds number
    for type 4 (step >= 1) and the flap angle [deg] for type 6. Results are stored in the polar.
    Points that do not converge are missing, and the core stops a run early if XFoil rejects the
    settings (e.g. a local Mach number above 1); both raise a ``MissingPointsWarning`` (details in
    ``log``). The core stores 0 as ``control`` of type 1-3 points (#27); their flap angle is
    ``polar.flap_angle``.

    Args:
        polar: Foil polar of type 1, 2, 3, 4 or 6.
        ranges: (start, end, step) ranges; the sweep follows start -> end.
        cl_sequence: Run over CL instead of alpha (types 1-3 only).

    Returns:
        All points of the polar (sorted by alpha, Re for type 4, flap angle for type 6) and the log.

    Raises:
        ValueError: If the ranges or the sequence do not fit the polar, or a flap is needed but missing.
    """
    triples = [(float(start), float(end), float(step)) for start, end, step in ranges]
    log, errors = run_foil_polar(polar, triples, cl_sequence)
    if errors:
        warnings.warn(
            f"XFoil run of polar '{polar.name}': some points did not converge or the run stopped early; see the log",
            MissingPointsWarning,
            stacklevel=2,
        )
    return FoilResults(table=dict(polar.data()), log=log)
