"""Case descriptions: foils, plane, mixes and polars as plain JSON/YAML data that builds core objects.

The case classes are frozen dataclasses whose fields are JSON types or nested case classes, so tools
(e.g. Pydantic for the MCP server) can derive a schema from them. Field names are those of the Python
API (``Section``, ``WingSpec``, ``FixedSpeedPolar``, ...); building a case only calls that API.
"""

import contextlib
import dataclasses
import importlib
import json
import math
import types
import typing
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Literal

from flow5._core import Foil, Plane, PlanePolar, foil_names
from flow5.analysis import (
    AIR_DENSITY,
    AIR_KINEMATIC_VISCOSITY,
    DEFAULT_NCRIT,
    AnalysisMethod,
    ControlPolar,
    FixedAlphaPolar,
    FixedLiftPolar,
    FixedSpeedPolar,
    FlapKey,
    GlidePolar,
    Inertia,
    Mix,
    OperatingPointsPolar,
    PlanePolarSpec,
    ReferenceDimensions,
    SideslipPolar,
    StabilityPolar,
    ViscousDrag,
    create_polar,
)
from flow5.flap_sweep import SweepPolar
from flow5.geometry import (
    DEFAULT_BUNCH_DISTRIBUTION,
    DEFAULT_FUSE_HOOP_PANELS,
    DEFAULT_FUSE_X_PANELS,
    DEFAULT_NURBS_DEGREE,
    DEFAULT_X_PANELS,
    DEFAULT_Y_PANELS,
    Frame,
    FuseSpec,
    PanelDistribution,
    PointMass,
    Section,
    WingSpec,
    WingType,
    build_plane,
)

DEFAULT_NACA_POINTS = 100
DEFAULT_HINGE_Y = 0.5
YAML_SUFFIXES = (".yaml", ".yml")

Vector3 = tuple[float, float, float]
FramePoint = tuple[float, float]
Range = tuple[float, float]
PolarSpecClass = type[PlanePolarSpec]
JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]


class CaseError(ValueError):
    """Invalid case description; the message starts with the path of the offending field."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}" if path else message)
        self.path = path


class CaseRecord:
    """Base of all case classes; Pydantic schemas built from them reject unknown fields like ``CaseReader``."""

    __pydantic_config__: ClassVar[dict[str, str]] = {"extra": "forbid"}


@dataclass(frozen=True, kw_only=True)
class Hinge(CaseRecord):
    """Flap hinge of a foil: x as fraction of the chord, y as fraction of the local thickness."""

    x_hinge: float
    y_hinge: float = DEFAULT_HINGE_Y


@dataclass(frozen=True, kw_only=True)
class Repanel(CaseRecord):
    """Panel redistribution of a foil: number of panels and bunching (0 uniform ... 1 maximum)."""

    panels: int
    bunching: float


@dataclass(frozen=True, kw_only=True)
class FoilCase(CaseRecord):
    """Foil from a NACA designation (``naca``, e.g. "0012" or 2410, generated with ``panels`` points) or a .dat file.

    Give 4/5-digit designations with a leading zero as strings: YAML reads ``0012`` as an octal number.

    ``te_flap_hinge`` adds a trailing-edge flap (3D: a wing strip has a flap when the foils at both of
    its ends have one); ``le_flap_hinge`` is used by 2D analyses only.
    """

    name: str
    naca: str | int | None = None
    dat: str | None = None
    panels: int = DEFAULT_NACA_POINTS
    repanel: Repanel | None = None
    te_flap_hinge: Hinge | None = None
    le_flap_hinge: Hinge | None = None


@dataclass(frozen=True, kw_only=True)
class SectionCase(CaseRecord):
    """Wing section as ``flow5.Section``; foils are given by name."""

    y: float
    chord: float
    foil: str
    offset: float = 0.0
    dihedral: float = 0.0
    twist: float = 0.0
    nx: int = DEFAULT_X_PANELS
    ny: int = DEFAULT_Y_PANELS
    x_distribution: PanelDistribution = PanelDistribution.TANH
    y_distribution: PanelDistribution = PanelDistribution.UNIFORM
    left_foil: str | None = None


@dataclass(frozen=True, kw_only=True)
class PointMassCase(CaseRecord):
    """Point mass [kg] at a position [m], as ``flow5.PointMass``."""

    mass: float
    position: Vector3
    tag: str = ""


@dataclass(frozen=True, kw_only=True)
class WingCase(CaseRecord):
    """Wing as ``flow5.WingSpec``: sections from root (y = 0) to tip."""

    name: str
    sections: tuple[SectionCase, ...]
    type: WingType = WingType.MAIN
    position: Vector3 = (0.0, 0.0, 0.0)
    rx: float = 0.0
    ry: float = 0.0
    symmetric: bool = True
    two_sided: bool | None = None
    closed_inner_side: bool | None = None
    tip_strips: int = 1
    structural_mass: float = 0.0
    point_masses: tuple[PointMassCase, ...] = ()


@dataclass(frozen=True, kw_only=True)
class FrameCase(CaseRecord):
    """Fuselage frame as ``flow5.Frame``: control points (y, z) [m] of the right half, from the top to the keel."""

    x: float
    points: tuple[FramePoint, ...]
    x_panels: int = 1
    angle: float = 0.0


@dataclass(frozen=True, kw_only=True)
class FuseCase(CaseRecord):
    """NURBS fuselage as ``flow5.FuseSpec``: frames from nose to tail, all with the same number of points.

    The plane gets the core's default fuselage mesh; a mesh conforming to the wings (``Plane.mesh_fuse``)
    is not part of the case.
    """

    name: str
    frames: tuple[FrameCase, ...]
    position: Vector3 = (0.0, 0.0, 0.0)
    x_panels: int = DEFAULT_FUSE_X_PANELS
    hoop_panels: int = DEFAULT_FUSE_HOOP_PANELS
    u_degree: int = DEFAULT_NURBS_DEGREE
    v_degree: int = DEFAULT_NURBS_DEGREE
    u_edge_weight: float = 1.0
    v_edge_weight: float = 1.0
    bunch_amplitude: float = 0.0
    bunch_distribution: float = DEFAULT_BUNCH_DISTRIBUTION
    structural_mass: float = 0.0
    point_masses: tuple[PointMassCase, ...] = ()


@dataclass(frozen=True, kw_only=True)
class PlaneCase(CaseRecord):
    """Plane built from ``wings`` (and an optional ``fuse``) or read from an existing flow5 plane ``xml`` file.

    A plane XML references its foils by name and carries no hinges: list the foils in the case.
    """

    name: str
    wings: tuple[WingCase, ...] = ()
    fuse: FuseCase | None = None
    point_masses: tuple[PointMassCase, ...] = ()
    thick_surfaces: bool = False
    xml: str | None = None


@dataclass(frozen=True, kw_only=True)
class MixCase(CaseRecord):
    """Named flap combination with a gain per flap name (``Plane.flaps``), e.g. elevon pitch/roll."""

    name: str
    gains: dict[str, float]


@dataclass(frozen=True, kw_only=True)
class InertiaCase(CaseRecord):
    """Explicit mass [kg], centre of gravity [m] and inertia tensor about the CoG [kg.m2]."""

    mass: float
    cog: Vector3
    ixx: float = 0.0
    iyy: float = 0.0
    izz: float = 0.0
    ixz: float = 0.0


@dataclass(frozen=True, kw_only=True)
class PolarCaseOptions(CaseRecord):
    """Options shared by all plane polar types, as ``PlanePolarSpec`` (SI units, angles in deg)."""

    name: str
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
    reference_dimensions: Vector3 | None = None
    include_other_wing_areas: bool = False
    inertia: InertiaCase | None = None


@dataclass(frozen=True, kw_only=True)
class FixedSpeedPolarCase(PolarCaseOptions):
    """Type 1: fixed velocity [m/s]; runs over alpha [deg]. ``flaps``: deflection [deg] per flap name."""

    SPEC: ClassVar[PolarSpecClass] = FixedSpeedPolar
    type: Literal["fixed_speed"]
    velocity: float
    beta: float = 0.0
    flaps: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class FixedLiftPolarCase(PolarCaseOptions):
    """Type 2: velocity from lift = weight; runs over alpha [deg]."""

    SPEC: ClassVar[PolarSpecClass] = FixedLiftPolar
    type: Literal["fixed_lift"]
    beta: float = 0.0
    flaps: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class GlidePolarCase(PolarCaseOptions):
    """Type 3: unpowered glide; runs over alpha [deg]."""

    SPEC: ClassVar[PolarSpecClass] = GlidePolar
    type: Literal["glide"]
    beta: float = 0.0
    flaps: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class FixedAlphaPolarCase(PolarCaseOptions):
    """Type 4: fixed alpha [deg]; runs over velocity [m/s]."""

    SPEC: ClassVar[PolarSpecClass] = FixedAlphaPolar
    type: Literal["fixed_alpha"]
    alpha: float
    beta: float = 0.0
    flaps: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class SideslipPolarCase(PolarCaseOptions):
    """Type 5: fixed alpha [deg] and velocity [m/s]; runs over beta [deg]."""

    SPEC: ClassVar[PolarSpecClass] = SideslipPolar
    type: Literal["sideslip"]
    alpha: float
    velocity: float
    flaps: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class OperatingPointsPolarCase(PolarCaseOptions):
    """Type 8: free (alpha, beta, velocity) points."""

    SPEC: ClassVar[PolarSpecClass] = OperatingPointsPolar
    type: Literal["operating_points"]
    flaps: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class ControlPolarCase(PolarCaseOptions):
    """Type 6: (min, max) ranges over the run parameter t in [0, 1]; ``tilt`` by wing name."""

    SPEC: ClassVar[PolarSpecClass] = ControlPolar
    type: Literal["control"]
    velocity: Range
    alpha: Range = (0.0, 0.0)
    beta: Range = (0.0, 0.0)
    phi: Range = (0.0, 0.0)
    mass: Range | None = None
    cog_x: Range | None = None
    cog_z: Range | None = None
    tilt: dict[str, Range] = field(default_factory=dict)
    flaps: dict[str, Range] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class StabilityPolarCase(PolarCaseOptions):
    """Type 7: trimmed points over the control value; flap = gain x control.

    ``flap_gains`` is the name of a mix or a gain per flap name; ``controls`` names the mixes that get
    control derivatives (time response inputs).
    """

    SPEC: ClassVar[PolarSpecClass] = StabilityPolar
    type: Literal["stability"]
    flap_gains: str | dict[str, float] = field(default_factory=dict)
    controls: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class XmlPolarCase(CaseRecord):
    """Plane polar read from an existing flow5 analysis XML file."""

    name: str
    xml: str
    type: Literal["xml"]


PolarCase = (
    FixedSpeedPolarCase
    | FixedLiftPolarCase
    | GlidePolarCase
    | FixedAlphaPolarCase
    | SideslipPolarCase
    | ControlPolarCase
    | StabilityPolarCase
    | OperatingPointsPolarCase
    | XmlPolarCase
)
POLAR_CASES: dict[str, type] = {
    typing.get_type_hints(cls)["type"].__args__[0]: cls for cls in typing.get_args(PolarCase)
}


@dataclass(frozen=True, kw_only=True)
class Case(CaseRecord):
    """A complete case: foils first, then the plane that uses them, flap mixes and polars."""

    foils: tuple[FoilCase, ...] = ()
    plane: PlaneCase | None = None
    mixes: tuple[MixCase, ...] = ()
    polars: tuple[PolarCase, ...] = ()


@dataclass(frozen=True)
class CaseObjects:
    """Core objects built from a case, by name."""

    foils: dict[str, Foil]
    plane: Plane | None
    polars: dict[str, PlanePolar]


class CaseReader:
    """Turns plain dicts and lists (parsed JSON/YAML) into case dataclasses, checking every field."""

    def read(self, data: object, target: object, path: str) -> object:
        """Value of type ``target`` from plain data; raises CaseError with the field path."""
        origin = typing.get_origin(target)
        if dataclasses.is_dataclass(target):
            return self._dataclass(data, typing.cast(type, target), path)
        if origin in (types.UnionType, typing.Union):
            return self._union(data, typing.get_args(target), path)
        if origin is tuple:
            return self._tuple(data, typing.get_args(target), path)
        if origin is dict:
            return self._dict(data, typing.get_args(target)[1], path)
        return self._scalar(data, target, path)

    def _dataclass(self, data: object, cls: type, path: str) -> object:
        if not isinstance(data, Mapping) or not all(isinstance(key, str) for key in data):
            raise CaseError(path, f"expected an object with fields of {cls.__name__}")
        _check_field_names(data, cls, path)
        hints = typing.get_type_hints(cls)
        values = {name: self.read(value, hints[name], _join(path, name)) for name, value in data.items()}
        return cls(**values)

    def _union(self, data: object, options: tuple[object, ...], path: str) -> object:
        if data is None and type(None) in options:
            return None
        if any(option in POLAR_CASES.values() for option in options):
            return self._polar(data, path)
        candidates = [option for option in options if option is not type(None)]
        if len(candidates) == 1:
            return self.read(data, candidates[0], path)
        return self._first_match(data, candidates, path)

    def _first_match(self, data: object, candidates: list[object], path: str) -> object:
        errors = []
        for option in candidates:
            try:
                return self.read(data, option, path)
            except CaseError as error:
                errors.append(str(error).removeprefix(f"{path}: "))
        raise CaseError(path, "; or ".join(errors))

    def _polar(self, data: object, path: str) -> object:
        kind = data.get("type") if isinstance(data, Mapping) else None
        if kind not in POLAR_CASES:
            raise CaseError(_join(path, "type"), f"polar type must be one of {', '.join(POLAR_CASES)} (got {kind!r})")
        return self._dataclass(data, POLAR_CASES[kind], path)

    def _tuple(self, data: object, items: tuple[object, ...], path: str) -> tuple[object, ...]:
        if not isinstance(data, Sequence) or isinstance(data, str):
            raise CaseError(path, "expected a list")
        if len(items) == 2 and items[1] is Ellipsis:
            return tuple(self.read(value, items[0], f"{path}[{i}]") for i, value in enumerate(data))
        if len(data) != len(items):
            raise CaseError(path, f"expected a list of {len(items)} numbers")
        return tuple(self.read(value, item, f"{path}[{i}]") for i, (value, item) in enumerate(zip(data, items)))

    def _dict(self, data: object, value_type: object, path: str) -> dict[str, object]:
        if not isinstance(data, Mapping) or not all(isinstance(key, str) for key in data):
            raise CaseError(path, "expected an object with string keys")
        return {key: self.read(value, value_type, f"{path}[{key!r}]") for key, value in data.items()}

    def _scalar(self, data: object, target: object, path: str) -> object:
        if typing.get_origin(target) is Literal:
            if data not in typing.get_args(target):
                raise CaseError(path, f"expected {' or '.join(map(repr, typing.get_args(target)))}")
            return data
        if isinstance(target, type) and issubclass(target, str) and target is not str:
            return self._enum(data, target, path)
        return _checked_scalar(data, target, path)

    def _enum(self, data: object, target: type, path: str) -> object:
        try:
            return target(data)
        except ValueError:
            choices = ", ".join(member.value for member in typing.cast(type[PanelDistribution], target))
            raise CaseError(path, f"expected one of {choices} (got {data!r})") from None


def _check_field_names(data: Mapping[str, object], cls: type, path: str) -> None:
    known = {f.name: f for f in dataclasses.fields(cls) if f.init}
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise CaseError(path, f"unknown field(s) {', '.join(unknown)}; fields of {cls.__name__}: {', '.join(known)}")
    missing = [name for name, f in known.items() if name not in data and _is_required(f)]
    if missing:
        raise CaseError(path, f"missing field(s) {', '.join(missing)} of {cls.__name__}")


def _is_required(f: dataclasses.Field[object]) -> bool:
    return f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING


def _join(path: str, name: str) -> str:
    return f"{path}.{name}" if path else name


def _checked_scalar(data: object, target: object, path: str) -> object:
    if target is float and isinstance(data, int | float) and not isinstance(data, bool):
        return _finite_float(data, path)
    if target in (int, str, bool) and type(data) is target:
        return data
    names = {float: "a number", int: "an integer", str: "a string", bool: "true or false", type(None): "null"}
    raise CaseError(path, f"expected {names.get(typing.cast(type, target), target)} (got {data!r})")


def _finite_float(data: float, path: str) -> float:
    try:
        number = float(data)
    except OverflowError:
        number = math.inf
    if not math.isfinite(number):
        raise CaseError(path, f"expected a finite number (got {data})")
    return number


def case_from_dict(data: object) -> Case:
    """Case from parsed JSON/YAML data.

    Raises:
        CaseError: If a field is unknown, missing or of the wrong type; the message names its path,
            e.g. ``plane.wings[0].sections[2].chord``.
    """
    return typing.cast(Case, CaseReader().read(data, Case, ""))


def case_to_dict(value: object, omit_defaults: bool = True) -> JsonValue:
    """Plain JSON data of a case (or a part of it); fields equal to their default are left out."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _dataclass_to_dict(value, omit_defaults)
    if isinstance(value, tuple | list):
        return [case_to_dict(item, omit_defaults) for item in value]
    if isinstance(value, dict):
        return {key: case_to_dict(item, omit_defaults) for key, item in value.items()}
    if isinstance(value, str):
        return str(value)
    return typing.cast(JsonValue, value)


def _dataclass_to_dict(value: object, omit_defaults: bool) -> JsonValue:
    kept = [f for f in dataclasses.fields(typing.cast(type, value)) if not (omit_defaults and _has_default_value(value, f))]
    return {f.name: case_to_dict(getattr(value, f.name), omit_defaults) for f in kept}


def _has_default_value(value: object, f: dataclasses.Field[object]) -> bool:
    if f.default is not dataclasses.MISSING:
        return getattr(value, f.name) == f.default
    if f.default_factory is not dataclasses.MISSING:
        return getattr(value, f.name) == f.default_factory()
    return False


def load_case(path: str | Path) -> Case:
    """Read a case from a .json or .yaml/.yml file; relative ``dat``/``xml`` paths refer to its folder.

    YAML needs the optional dependency PyYAML (``pip install flow5[yaml]``).

    Raises:
        OSError: If the file cannot be read.
        CaseError: If the content is not a valid case.
    """
    file = Path(path)
    text = file.read_text(encoding="utf-8")
    data = _parse_yaml(text, file) if file.suffix.lower() in YAML_SUFFIXES else _parse_json(text, file)
    return resolve_paths(case_from_dict(data), file.parent)


def save_case(case: Case, path: str | Path) -> None:
    """Write a case as .json or .yaml/.yml (by suffix), leaving out default values."""
    file = Path(path)
    data = case_to_dict(case)
    if file.suffix.lower() in YAML_SUFFIXES:
        text = _yaml_module().safe_dump(data, sort_keys=False, allow_unicode=True)
    else:
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    file.write_text(text, encoding="utf-8")


def _parse_json(text: str, file: Path) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise CaseError("", f"{file}: invalid JSON: {error}") from None


def _parse_yaml(text: str, file: Path) -> object:
    yaml = _yaml_module()
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise CaseError("", f"{file}: invalid YAML: {error}") from None


def _yaml_module() -> types.ModuleType:
    try:
        return importlib.import_module("yaml")
    except ImportError as error:
        raise ImportError("YAML case files need PyYAML: pip install flow5[yaml]") from error


def resolve_paths(case: Case, folder: Path) -> Case:
    """Case with foil ``dat`` and plane/polar ``xml`` paths made absolute, relative ones taken from ``folder``."""

    def resolved(name: str | None) -> str | None:
        return None if name is None else str((folder / name).resolve())

    foils = tuple(dataclasses.replace(foil, dat=resolved(foil.dat)) for foil in case.foils)
    plane = case.plane and dataclasses.replace(case.plane, xml=resolved(case.plane.xml))
    polars = tuple(
        dataclasses.replace(polar, xml=str(resolved(polar.xml))) if isinstance(polar, XmlPolarCase) else polar
        for polar in case.polars
    )
    return dataclasses.replace(case, foils=foils, plane=plane, polars=polars)


def build_foil(case: FoilCase, path: str = "foil") -> Foil:
    """Create a foil in the core from its description.

    Raises:
        CaseError: If the description is invalid or the core rejects it.
    """
    if (case.naca is None) == (case.dat is None):
        raise CaseError(path, "give exactly one of naca or dat")
    with _at(path):
        foil = (
            Foil.naca(_naca_digits(case.naca, f"{path}.naca"), case.panels, case.name)
            if case.naca is not None
            else Foil.from_dat(str(case.dat), case.name)
        )
        if case.repanel is not None:
            foil.repanel(case.repanel.panels, case.repanel.bunching)
        if case.te_flap_hinge is not None:
            foil.set_te_flap(case.te_flap_hinge.x_hinge, case.te_flap_hinge.y_hinge)
        if case.le_flap_hinge is not None:
            foil.set_le_flap(case.le_flap_hinge.x_hinge, case.le_flap_hinge.y_hinge)
    return foil


def _naca_digits(designation: str | int, path: str) -> int:
    if isinstance(designation, str) and not (designation.isdecimal() and designation.isascii()):
        raise CaseError(path, f"expected a 4- or 5-digit NACA designation (got {designation!r})")
    return int(designation)


def plane_specs(case: PlaneCase, path: str = "plane") -> tuple[list[WingSpec], list[PointMass]]:
    """Wing and point mass descriptions of a built plane case, checked without the core."""
    wings = [_wing_spec(wing, f"{path}.wings[{i}]") for i, wing in enumerate(case.wings)]
    with _at(f"{path}.point_masses"):
        masses = [_point_mass(mass) for mass in case.point_masses]
    return wings, masses


def _wing_spec(case: WingCase, path: str) -> WingSpec:
    sections = []
    for i, section in enumerate(case.sections):
        with _at(f"{path}.sections[{i}]"):
            sections.append(_construct(Section, _fields(section)))
    with _at(path):
        values = _fields(case) | {"sections": sections, "point_masses": [_point_mass(m) for m in case.point_masses]}
        return _construct(WingSpec, values)


def _point_mass(case: PointMassCase) -> PointMass:
    return PointMass(case.mass, case.position, case.tag)


def fuse_spec(case: FuseCase, path: str = "plane.fuse") -> FuseSpec:
    """Fuselage description of a fuselage case, checked without the core."""
    frames = []
    for i, frame in enumerate(case.frames):
        with _at(f"{path}.frames[{i}]"):
            frames.append(_construct(Frame, _fields(frame)))
    with _at(path):
        values = _fields(case) | {"frames": frames, "point_masses": [_point_mass(m) for m in case.point_masses]}
        return _construct(FuseSpec, values)


def build_plane_case(case: PlaneCase, path: str = "plane") -> Plane:
    """Create a plane in the core from wings or from its XML file; the foils must exist.

    Raises:
        CaseError: If the description is invalid, a foil is unknown or the core rejects the plane.
    """
    if bool(case.wings) == (case.xml is not None):
        raise CaseError(path, "give exactly one of wings or xml")
    if case.xml is not None and case.fuse is not None:
        raise CaseError(f"{path}.fuse", "a plane read from xml takes its fuselage from the file")
    if case.xml is not None:
        with _at(f"{path}.xml"):
            return Plane.from_xml(case.xml, case.name, case.thick_surfaces)
    _check_foils_exist(case, path)
    wings, masses = plane_specs(case, path)
    fuse = fuse_spec(case.fuse, f"{path}.fuse") if case.fuse is not None else None
    with _at(path):
        return build_plane(case.name, wings, masses, case.thick_surfaces, fuse)


def _check_foils_exist(case: PlaneCase, path: str) -> None:
    known = foil_names()
    for i, wing in enumerate(case.wings):
        for j, section in enumerate(wing.sections):
            for name, foil in (("foil", section.foil), ("left_foil", section.left_foil)):
                if foil is not None and foil not in known:
                    where = f"{path}.wings[{i}].sections[{j}].{name}"
                    raise CaseError(where, f"unknown foil {foil!r}, known: {', '.join(known) or 'none'}")


def polar_spec(case: PolarCase, mixes: Sequence[MixCase] = (), path: str = "polar") -> PlanePolarSpec:
    """Python API polar description (e.g. ``FixedSpeedPolar``) of a polar case; mixes by name.

    Raises:
        CaseError: If the case is an XML polar, names an unknown mix or has invalid values.
    """
    if isinstance(case, XmlPolarCase):
        raise CaseError(path, "an XML polar has no description; it is read from its file")
    values = {name: value for name, value in _fields(case).items() if name not in ("name", "type")}
    if case.inertia is not None:
        values["inertia"] = _construct(Inertia, _fields(case.inertia))
    if isinstance(case, StabilityPolarCase):
        values |= _stability_mixes(case, {mix.name: mix for mix in mixes}, path)
    with _at(path):
        return _construct(case.SPEC, values)


def sweep_spec(case: PolarCase, mixes: Sequence[MixCase] = (), path: str = "polar") -> SweepPolar:
    """Polar description of a case that ``sweep_flaps`` can run (types 1 to 5 with fixed flaps).

    Raises:
        CaseError: If the polar type cannot be swept or the case is invalid.
    """
    spec = polar_spec(case, mixes, path)
    if not isinstance(spec, FixedSpeedPolar | FixedLiftPolar | FixedAlphaPolar | SideslipPolar):
        raise CaseError(f"{path}.type", "a flap sweep needs a fixed_speed, fixed_lift, glide, fixed_alpha or sideslip polar")
    return spec


def _stability_mixes(case: StabilityPolarCase, mixes: Mapping[str, MixCase], path: str) -> dict[str, object]:
    def mix(name: str, where: str) -> Mix:
        if name not in mixes:
            raise CaseError(where, f"unknown mix {name!r}, known: {', '.join(mixes) or 'none'}")
        gains: dict[FlapKey, float] = {flap: gain for flap, gain in mixes[name].gains.items()}
        return Mix(name, gains)

    gains = mix(case.flap_gains, f"{path}.flap_gains") if isinstance(case.flap_gains, str) else case.flap_gains
    controls = [mix(name, f"{path}.controls[{i}]") for i, name in enumerate(case.controls)]
    return {"flap_gains": gains, "controls": controls}


def create_polar_case(plane: Plane, case: PolarCase, mixes: Sequence[MixCase] = (), path: str = "polar") -> PlanePolar:
    """Create a plane polar in the core from its description or XML file.

    Raises:
        CaseError: If the description is invalid or does not fit the plane (e.g. unknown flap name).
    """
    if isinstance(case, XmlPolarCase):
        with _at(f"{path}.xml"):
            return PlanePolar.from_xml(case.xml, plane, case.name)
    spec = polar_spec(case, mixes, path)
    with _at(path):
        return create_polar(plane, spec, case.name)


def build_case(case: Case) -> CaseObjects:
    """Create all foils, the plane and its polars of a case in the core, in this order.

    Raises:
        CaseError: If a part is invalid; objects built before the failing part stay in the database.
    """
    _check_unique_names("foils", [foil.name for foil in case.foils])
    _check_unique_names("polars", [polar.name for polar in case.polars])
    _check_unique_names("mixes", [mix.name for mix in case.mixes])
    foils = {foil.name: build_foil(foil, f"foils[{i}]") for i, foil in enumerate(case.foils)}
    if case.plane is None:
        if case.polars:
            raise CaseError("plane", "polars need a plane")
        return CaseObjects(foils, None, {})
    plane = build_plane_case(case.plane)
    polars = {
        polar.name: create_polar_case(plane, polar, case.mixes, f"polars[{i}]") for i, polar in enumerate(case.polars)
    }
    return CaseObjects(foils, plane, polars)


def _check_unique_names(path: str, names: Sequence[str]) -> None:
    for i, name in enumerate(names):
        if name in names[:i]:
            raise CaseError(f"{path}[{i}].name", f"{name!r} is used twice")


def find_polar(case: Case, name: str) -> PolarCase:
    """Polar case by name.

    Raises:
        CaseError: If the case has no polar of that name.
    """
    for polar in case.polars:
        if polar.name == name:
            return polar
    raise CaseError("polars", f"no polar named {name!r}, known: {', '.join(p.name for p in case.polars) or 'none'}")


def _construct[T](factory: Callable[..., T], values: Mapping[str, object]) -> T:
    return factory(**values)


def _fields(value: object) -> dict[str, object]:
    return {f.name: getattr(value, f.name) for f in dataclasses.fields(typing.cast(type, value))}


@contextlib.contextmanager
def _at(path: str) -> Iterator[None]:
    """Prefix ValueErrors raised inside the block with a case path."""
    try:
        yield
    except CaseError:
        raise
    except ValueError as error:
        raise CaseError(path, str(error)) from error
