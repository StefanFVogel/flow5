"""Plane polar descriptions for all core polar types (T1-T8), their creation, runs and results."""

import importlib
import math
import re
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

import numpy as np
from numpy.typing import NDArray

from flow5._core import Plane, PlaneOpp, PlanePolar, PolarInput, create_plane_polar
from flow5._core import run_plane_logged as _run_plane_logged
from flow5._core import run_plane_points_logged as _run_plane_points_logged

FlapKey = str | tuple[int, int]
Range = tuple[float, float]
Vector3 = tuple[float, float, float]

DEFAULT_MAX_THREADS = 1
DEFAULT_NCRIT = 9.0
AIR_DENSITY = 1.225  # kg/m3, sea level ISA
AIR_KINEMATIC_VISCOSITY = 1.5e-5  # m2/s
RESULT_COLUMNS = (
    "alpha",
    "beta",
    "phi",
    "ctrl",
    "velocity",
    "mass",
    "cl",
    "cd",
    "cd_induced",
    "cd_viscous",
    "cy",
    "croll",
    "cm",
    "cn",
)
# wording of the core's PlaneTask messages for points it skips or discards, and for warnings and errors
LOG_ISSUE = re.compile(r"warning|error|unsuccessful|failure|skipping|discarding|abort|singular", re.IGNORECASE)


class MissingPointsWarning(UserWarning):
    """Some operating points of a run failed in the core and are not in the results."""


class AnalysisMethod(StrEnum):
    """3D method; VLM methods need thin surfaces."""

    VLM1 = "vlm1"
    VLM2 = "vlm2"
    QUADS = "quads"
    TRILINEAR = "trilinear"
    TRIUNIFORM = "triuniform"


class ReferenceDimensions(StrEnum):
    """Source of the reference area, span and chord (MAC) of the coefficients."""

    PROJECTED = "projected"
    PLANFORM = "planform"
    CUSTOM = "custom"


class ViscousDrag(StrEnum):
    """Viscous drag model: none, interpolated in the foils' type 1 polars, or XFoil on the fly."""

    NONE = "none"
    INTERPOLATED = "interpolated"
    ON_THE_FLY = "on_the_fly"


@dataclass(frozen=True)
class Inertia:
    """Explicit mass [kg], centre of gravity [m] and inertia tensor about the CoG [kg.m2]."""

    mass: float
    cog: Vector3
    ixx: float = 0.0
    iyy: float = 0.0
    izz: float = 0.0
    ixz: float = 0.0

    def __post_init__(self) -> None:
        if not (math.isfinite(self.mass) and self.mass > 0.0):
            raise ValueError("inertia: mass must be finite and > 0")


@dataclass(frozen=True)
class Mix:
    """Named combination of flaps with a gain each, e.g. an elevon pitch mix {left: +1, right: +1}.

    Used as an AVL-type control of a stability polar (control derivatives, time response) and as the
    flap gains of its control variable. Flaps are named as in ``Plane.flaps`` or given as (wing, index);
    unlisted flaps have gain 0.
    """

    name: str
    gains: Mapping[FlapKey, float]


class FlapIndex:
    """Maps flap names or (wing, index) keys of one plane to the core's per-wing and plane-wide order."""

    def __init__(self, plane: Plane) -> None:
        self._order = [(flap.wing, flap.index) for flap in plane.flaps]
        self._by_name = {flap.name: (flap.wing, flap.index) for flap in plane.flaps}
        self._counts = plane.flap_counts

    def position(self, key: FlapKey) -> tuple[int, int]:
        """(wing, index) of a flap given by name or (wing, index)."""
        position = self._by_name.get(key) if isinstance(key, str) else tuple(key)
        if position not in self._order:
            known = ", ".join(self._by_name) or "none"
            raise ValueError(f"unknown flap {key!r}; flaps of the plane: {known}")
        wing, index = position
        return wing, index

    def per_wing(self, values: Mapping[FlapKey, float]) -> list[list[float]]:
        """Values per wing and flap (left to right tip), 0 where not given."""
        table = [[0.0] * count for count in self._counts]
        seen: set[tuple[int, int]] = set()
        for key, value in values.items():
            position = self.position(key)
            if position in seen:
                raise ValueError(f"flap {key!r} is given twice (by name and by index)")
            seen.add(position)
            table[position[0]][position[1]] = _finite(value, f"flap {key!r}")
        return table

    def plane_wide(self, values: Mapping[FlapKey, float]) -> list[float]:
        """Values over all flaps of the plane in the core's AVL gain order."""
        return [value for wing in self.per_wing(values) for value in wing]


def _finite(value: float, what: str) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{what} must be finite (got {value})")
    return float(value)


def _range(value: Range, what: str) -> tuple[float, float]:
    low, high = value
    return _finite(low, what), _finite(high, what)


def _positive_range(value: Range, what: str) -> tuple[float, float]:
    low, high = _range(value, what)
    if min(low, high) <= 0.0:
        raise ValueError(f"{what} range must be > 0, got ({low}, {high})")
    return low, high


def _warn_viscous_drag_with_flaps(drag: ViscousDrag, deflected: bool, polar_type: int) -> None:
    if not deflected or drag == ViscousDrag.NONE:
        return
    if drag == ViscousDrag.INTERPOLATED:
        message = "interpolated viscous drag ignores flap deflections (#9); use ViscousDrag.ON_THE_FLY"
    elif polar_type in (ControlPolar.TYPE, StabilityPolar.TYPE):
        message = (
            f"on-the-fly viscous drag of type {polar_type} polars uses the stored flap settings, not the actual "
            "deflections (#9); the viscous drag of deflected flaps is not reliable"
        )
    else:
        return
    warnings.warn(message, stacklevel=4)


@dataclass(frozen=True, kw_only=True)
class PlanePolarSpec:
    """Options shared by all plane polar types (SI units, angles in deg).

    ``thin_surfaces`` defaults to the plane's mesh. ``ground_height`` [m] enables the ground effect.
    ``inertia`` defaults to the plane's masses. ``reference_dimensions`` (area, span, chord) are
    required for CUSTOM reference dimensions.
    """

    TYPE: ClassVar[int] = 0

    method: AnalysisMethod = AnalysisMethod.TRIUNIFORM
    thin_surfaces: bool | None = None
    viscous_drag: ViscousDrag = ViscousDrag.NONE
    ncrit: float = DEFAULT_NCRIT
    xtr_top: float = 1.0
    xtr_bot: float = 1.0
    transition_at_hinge: bool = False
    density: float = AIR_DENSITY
    kinematic_viscosity: float = AIR_KINEMATIC_VISCOSITY
    ground_height: float | None = None
    reference: ReferenceDimensions = ReferenceDimensions.PROJECTED
    reference_dimensions: tuple[float, float, float] | None = None
    include_other_wing_areas: bool = False
    inertia: Inertia | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "method", AnalysisMethod(self.method))
        object.__setattr__(self, "viscous_drag", ViscousDrag(self.viscous_drag))
        object.__setattr__(self, "reference", ReferenceDimensions(self.reference))
        if self.ground_height is not None and not self.ground_height > 0.0:
            raise ValueError("ground_height must be > 0 [m] (None: no ground effect)")
        if (self.reference == ReferenceDimensions.CUSTOM) != (self.reference_dimensions is not None):
            raise ValueError("reference_dimensions (area, span, chord) are required for, and only for, CUSTOM")

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        """Plain record for the core; subclasses add their type-specific fields."""
        record = PolarInput()
        record.type, record.method = self.TYPE, self.method.value
        record.thin_surfaces = not plane.thick_surfaces if self.thin_surfaces is None else self.thin_surfaces
        record.viscous = self.viscous_drag != ViscousDrag.NONE
        record.viscous_on_the_fly = self.viscous_drag == ViscousDrag.ON_THE_FLY
        record.transition_at_hinge, record.ncrit = self.transition_at_hinge, self.ncrit
        record.xtr_top, record.xtr_bot = self.xtr_top, self.xtr_bot
        record.density, record.kinematic_viscosity = self.density, self.kinematic_viscosity
        record.ground_effect = self.ground_height is not None
        record.ground_height = self.ground_height or 0.0
        record.reference, record.include_other_wing_areas = self.reference.value, self.include_other_wing_areas
        if self.reference_dimensions is not None:
            record.reference_area, record.reference_span, record.reference_chord = self.reference_dimensions
        self._fill_inertia(record)
        record.flap_angles = flaps.per_wing({})
        return record

    def _fill_inertia(self, record: PolarInput) -> None:
        record.plane_inertia = self.inertia is None
        if self.inertia is not None:
            x, y, z = self.inertia.cog
            record.mass, record.cog = self.inertia.mass, (float(x), float(y), float(z))
            record.inertia_tensor = (self.inertia.ixx, self.inertia.iyy, self.inertia.izz, self.inertia.ixz)


@dataclass(frozen=True, kw_only=True)
class _FixedFlapsPolar(PlanePolarSpec):
    """Polar with one fixed deflection [deg] per flap (+ = trailing edge down); unlisted flaps are 0."""

    flaps: Mapping[FlapKey, float] = field(default_factory=dict)

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        record = super().to_core(plane, flaps)
        record.flap_angles = flaps.per_wing(self.flaps)
        _warn_viscous_drag_with_flaps(self.viscous_drag, any(self.flaps.values()), self.TYPE)
        return record


@dataclass(frozen=True, kw_only=True)
class FixedSpeedPolar(_FixedFlapsPolar):
    """Type 1: fixed velocity [m/s] and sideslip; runs over alpha."""

    TYPE: ClassVar[int] = 1

    velocity: float
    beta: float = 0.0

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        record = super().to_core(plane, flaps)
        record.velocity, record.beta = self.velocity, self.beta
        return record


@dataclass(frozen=True, kw_only=True)
class FixedLiftPolar(_FixedFlapsPolar):
    """Type 2: the velocity of each point balances lift and weight; runs over alpha."""

    TYPE: ClassVar[int] = 2

    beta: float = 0.0

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        record = super().to_core(plane, flaps)
        record.beta = self.beta
        return record


@dataclass(frozen=True, kw_only=True)
class GlidePolar(FixedLiftPolar):
    """Type 3: unpowered glide, the velocity balances the resultant force and weight; runs over alpha."""

    TYPE: ClassVar[int] = 3


@dataclass(frozen=True, kw_only=True)
class FixedAlphaPolar(_FixedFlapsPolar):
    """Type 4: fixed alpha and sideslip [deg]; runs over velocity [m/s]."""

    TYPE: ClassVar[int] = 4

    alpha: float
    beta: float = 0.0

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        record = super().to_core(plane, flaps)
        record.alpha, record.beta = self.alpha, self.beta
        return record


@dataclass(frozen=True, kw_only=True)
class SideslipPolar(_FixedFlapsPolar):
    """Type 5: fixed alpha [deg] and velocity [m/s]; runs over the sideslip angle beta [deg]."""

    TYPE: ClassVar[int] = 5

    alpha: float
    velocity: float

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        record = super().to_core(plane, flaps)
        record.alpha, record.velocity = self.alpha, self.velocity
        return record


@dataclass(frozen=True, kw_only=True)
class OperatingPointsPolar(_FixedFlapsPolar):
    """Type 8: free (alpha, beta, velocity) points, run with ``run_points``."""

    TYPE: ClassVar[int] = 8


@dataclass(frozen=True, kw_only=True)
class ControlPolar(PlanePolarSpec):
    """Type 6: all parameters vary linearly between (min, max) with the run parameter t in [0, 1].

    ``flaps`` gives deflection ranges [deg] per flap, ``tilt`` the tilt range of whole wings by wing
    name. ``mass``, ``cog_x`` and ``cog_z`` default to the constant values of the plane or ``inertia``.
    No trimming takes place.
    """

    TYPE: ClassVar[int] = 6

    velocity: Range
    alpha: Range = (0.0, 0.0)
    beta: Range = (0.0, 0.0)
    phi: Range = (0.0, 0.0)
    mass: Range | None = None
    cog_x: Range | None = None
    cog_z: Range | None = None
    tilt: Mapping[str, Range] = field(default_factory=dict)
    flaps: Mapping[FlapKey, Range] = field(default_factory=dict)

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        record = super().to_core(plane, flaps)
        record.operating_ranges = [_positive_range(self.velocity, "velocity")] + [
            _range(r, name) for r, name in ((self.alpha, "alpha"), (self.beta, "beta"), (self.phi, "phi"))
        ]
        record.inertia_ranges = self._inertia_ranges(plane)
        record.angle_ranges = self._angle_ranges(plane, flaps)
        deflected = any(low or high for low, high in self.flaps.values())
        _warn_viscous_drag_with_flaps(self.viscous_drag, deflected, self.TYPE)
        return record

    def _inertia_ranges(self, plane: Plane) -> list[tuple[float, float]]:
        mass, (x, _, z) = (
            (plane.total_mass, plane.cog) if self.inertia is None else (self.inertia.mass, self.inertia.cog)
        )
        mass_range = (mass, mass) if self.mass is None else _positive_range(self.mass, "mass")
        cog = ((self.cog_x, x, "cog_x"), (self.cog_z, z, "cog_z"))
        return [mass_range] + [_range(given, name) if given is not None else (value, value) for given, value, name in cog]

    def _angle_ranges(self, plane: Plane, flaps: FlapIndex) -> list[list[tuple[float, float]]]:
        unknown = set(self.tilt) - set(plane.wing_names)
        if unknown:
            raise ValueError(f"unknown wing(s) in tilt: {', '.join(sorted(unknown))}")
        ambiguous = {name for name in self.tilt if plane.wing_names.count(name) > 1}
        if ambiguous:
            raise ValueError(f"tilt: wing name(s) used by several wings: {', '.join(sorted(ambiguous))}")
        ranges = [
            [self.tilt.get(name, (0.0, 0.0))] + [(0.0, 0.0)] * count
            for name, count in zip(plane.wing_names, plane.flap_counts)
        ]
        for key, flap_range in self.flaps.items():
            wing, index = flaps.position(key)
            ranges[wing][index + 1] = flap_range
        return [[_range(r, "angle range") for r in wing] for wing in ranges]


@dataclass(frozen=True, kw_only=True)
class StabilityPolar(PlanePolarSpec):
    """Type 7: trimmed points; runs over the control variable c.

    Each flap is deflected by ``flap_gains`` [deg per control unit] x c. For each c the core finds
    the trim alpha (Cm = 0) and the trim velocity (lift = weight), then stability derivatives, state
    matrices and modes, and control derivatives for each mix in ``controls``.
    """

    TYPE: ClassVar[int] = 7

    flap_gains: Mapping[FlapKey, float] | Mix = field(default_factory=dict)
    controls: Sequence[Mix] = ()

    def to_core(self, plane: Plane, flaps: FlapIndex) -> PolarInput:
        record = super().to_core(plane, flaps)
        gains = self.flap_gains.gains if isinstance(self.flap_gains, Mix) else self.flap_gains
        record.flap_angles = flaps.per_wing(gains)
        record.avl_controls = [(mix.name, flaps.plane_wide(mix.gains)) for mix in self.controls]
        _warn_viscous_drag_with_flaps(self.viscous_drag, any(gains.values()), self.TYPE)
        return record


def create_polar(plane: Plane, spec: PlanePolarSpec, name: str) -> PlanePolar:
    """Create a plane polar in the core from a description.

    Args:
        plane: Plane the polar belongs to.
        spec: Polar description, e.g. ``FixedSpeedPolar(velocity=15.0, flaps={"Main wing_flap_1": -3})``.
        name: Unique polar name on this plane.

    Returns:
        Handle to the new polar.

    Raises:
        ValueError: If the description does not fit the plane (unknown flap, mesh type) or is invalid.
    """
    if type(spec).TYPE == 0:
        raise TypeError("use one of the polar types (FixedSpeedPolar, ..., StabilityPolar)")
    return create_plane_polar(plane, name, spec.to_core(plane, FlapIndex(plane)))


@dataclass(frozen=True)
class PlaneResults:
    """Operating points of one run, with the scalar results as numpy columns, and the core's log of the run.

    The log explains points missing from ``points`` (e.g. no trim solution, no viscous convergence).
    """

    points: tuple[PlaneOpp, ...]
    log: str = ""

    @property
    def log_issues(self) -> tuple[str, ...]:
        """Warning and error lines of the log (e.g. no trim, viscous failures), once each in log order."""
        return log_issues(self.log)

    @property
    def table(self) -> dict[str, NDArray[np.float64]]:
        """Scalar results per point: alpha, beta, phi, ctrl, velocity, mass, cl, cd, ... (SI, deg)."""
        return {column: np.array([getattr(opp, column) for opp in self.points]) for column in RESULT_COLUMNS}

    def to_dataframe(self) -> object:
        """The table as a pandas DataFrame; pandas is an optional dependency."""
        return table_dataframe(self.table)


def log_issues(log: str) -> tuple[str, ...]:
    """Lines of a core log that report a warning, an error or a skipped point, stripped and without repeats."""
    lines = (line.strip() for line in log.splitlines())
    return tuple(dict.fromkeys(line for line in lines if LOG_ISSUE.search(line)))


def table_dataframe(table: Mapping[str, NDArray[np.float64]]) -> object:
    """A table of result columns as a pandas DataFrame; pandas is an optional dependency.

    Raises:
        ImportError: If pandas is not installed.
    """
    try:
        pandas = importlib.import_module("pandas")
    except ImportError as error:
        raise ImportError("to_dataframe needs pandas: pip install pandas") from error
    return pandas.DataFrame(table)


def run(
    plane: Plane, polar: PlanePolar, values: Sequence[float], max_threads: int = DEFAULT_MAX_THREADS
) -> PlaneResults:
    """Run a polar of types 1-7 over its running variable.

    The running variable is alpha [deg] for types 1-3, velocity [m/s] for type 4, beta [deg] for
    type 5, the range parameter t for type 6 and the control value for type 7. Points that fail in
    the core (e.g. no trim solution) are missing from the result; ``PlaneResults.log`` holds the
    core's log of the run. Results are also stored in the polar (``polar.data()``).
    """
    opps, log = _run_plane_logged(plane, polar, [float(v) for v in values], max_threads)
    return _checked(PlaneResults(tuple(opps), log), len(values))


def run_points(
    plane: Plane, polar: PlanePolar, points: Sequence[Vector3], max_threads: int = DEFAULT_MAX_THREADS
) -> PlaneResults:
    """Run a type 8 polar at (alpha [deg], beta [deg], velocity [m/s]) points."""
    triples = [(float(a), float(b), float(v)) for a, b, v in points]
    opps, log = _run_plane_points_logged(plane, polar, triples, max_threads)
    return _checked(PlaneResults(tuple(opps), log), len(triples))


def _checked(results: PlaneResults, requested: int) -> PlaneResults:
    missing = requested - len(results.points)
    if missing:
        warnings.warn(
            f"{missing} of {requested} operating points failed in the core (e.g. no trim solution, "
            "no viscous convergence) and are missing from the results",
            MissingPointsWarning,
            stacklevel=3,
        )
    return results
