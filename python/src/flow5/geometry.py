"""Declarative plane geometry: wings, sections and masses that build_plane turns into a core plane once."""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from flow5._core import Foil, Plane, PointMassInput, SectionInput, WingInput
from flow5._core import build_plane as _build_plane

DEFAULT_X_PANELS = 12
DEFAULT_Y_PANELS = 10
MIN_SECTION_GAP = 1.0e-4  # m, WingXfl::s_MinSurfaceLength: the core drops shorter strips

Vector3 = tuple[float, float, float]


class PanelDistribution(StrEnum):
    """Panel spacing along the chord (x) or the span (y) of a wing section; values are the core's names."""

    UNIFORM = "UNIFORM"
    COSINE = "COSINE"
    SINE = "SINE"
    INV_SINE = "INV_SINE"
    INV_SINH = "INV_SINH"
    TANH = "TANH"
    EXP = "EXP"
    INV_EXP = "INV_EXP"


class WingType(StrEnum):
    """Role of a wing in the plane; the core uses it for reference dimensions (main wing) and display."""

    MAIN = "main"
    ELEVATOR = "elevator"
    FIN = "fin"
    OTHER = "other"


def _foil_name(foil: Foil | str) -> str:
    return foil if isinstance(foil, str) else foil.name


def _vector(position: Vector3) -> Vector3:
    x, y, z = position
    return (float(x), float(y), float(z))


def _require_finite(owner: str, **values: float) -> None:
    for name, value in values.items():
        if not math.isfinite(value):
            raise ValueError(f"{owner}: {name} must be finite (got {value})")


@dataclass(frozen=True)
class Section:
    """Wing section; the panel counts and distributions apply to the strip from this section to the next.

    Lengths in m, angles in deg. ``y`` is the span position of the section on the right half wing,
    ``offset`` the x position of its leading edge relative to the root leading edge. The foil applies
    to both sides unless ``left_foil`` is given (only on wings with ``symmetric=False``). A strip between two sections carries a trailing-edge
    flap only if the foils of both sections have a hinge (``Foil.set_te_flap``).
    """

    y: float
    chord: float
    foil: Foil | str
    offset: float = 0.0
    dihedral: float = 0.0
    twist: float = 0.0
    nx: int = DEFAULT_X_PANELS
    ny: int = DEFAULT_Y_PANELS
    x_distribution: PanelDistribution = PanelDistribution.TANH
    y_distribution: PanelDistribution = PanelDistribution.UNIFORM
    left_foil: Foil | str | None = None

    def __post_init__(self) -> None:
        owner = f"section at y={self.y}"
        _require_finite(owner, y=self.y, chord=self.chord, offset=self.offset, dihedral=self.dihedral, twist=self.twist)
        if self.chord <= 0.0 or self.y < 0.0:
            raise ValueError(f"{owner}: requires chord > 0 and y >= 0")
        if self.nx < 1 or self.ny < 1:
            raise ValueError(f"{owner}: nx and ny must be >= 1")
        object.__setattr__(self, "x_distribution", PanelDistribution(self.x_distribution))
        object.__setattr__(self, "y_distribution", PanelDistribution(self.y_distribution))

    def to_core(self) -> SectionInput:
        """Plain record for the core builder."""
        record = SectionInput()
        record.y, record.chord, record.offset = self.y, self.chord, self.offset
        record.dihedral, record.twist = self.dihedral, self.twist
        record.nx, record.ny = self.nx, self.ny
        record.x_distribution, record.y_distribution = self.x_distribution.value, self.y_distribution.value
        record.right_foil = _foil_name(self.foil)
        record.left_foil = _foil_name(self.left_foil if self.left_foil is not None else self.foil)
        return record


@dataclass(frozen=True)
class PointMass:
    """Concentrated mass [kg] at a position [m] in plane (or, on a wing, wing) coordinates."""

    mass: float
    position: Vector3
    tag: str = ""

    def __post_init__(self) -> None:
        _require_finite(
            f"point mass '{self.tag}'", mass=self.mass, x=self.position[0], y=self.position[1], z=self.position[2]
        )
        if self.mass < 0.0:
            raise ValueError(f"point mass '{self.tag}': mass must be >= 0")

    def to_core(self) -> PointMassInput:
        """Plain record for the core builder."""
        record = PointMassInput()
        record.mass, record.position, record.tag = self.mass, _vector(self.position), self.tag
        return record


@dataclass(frozen=True)
class WingSpec:
    """Wing made of sections from root (y = 0) to tip, placed at ``position`` (root leading edge) [m].

    ``rx``/``ry`` rotate the wing about the x/y axis [deg] (e.g. rx = -90 for a fin). A symmetric
    wing uses the same foils on both halves. ``two_sided`` builds both halves; by default a fin is
    single-sided with a closed inner side, like the core's default fin, other wings are two-sided.
    """

    name: str
    sections: Sequence[Section]
    type: WingType = WingType.MAIN
    position: Vector3 = (0.0, 0.0, 0.0)
    rx: float = 0.0
    ry: float = 0.0
    symmetric: bool = True
    two_sided: bool | None = None
    closed_inner_side: bool | None = None
    tip_strips: int = 1
    structural_mass: float = 0.0
    point_masses: Sequence[PointMass] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("wing name must not be empty")
        object.__setattr__(self, "type", WingType(self.type))
        object.__setattr__(self, "sections", tuple(self.sections))
        object.__setattr__(self, "point_masses", tuple(self.point_masses))
        is_fin = self.type == WingType.FIN
        if self.two_sided is None:
            object.__setattr__(self, "two_sided", not is_fin)
        if self.closed_inner_side is None:
            object.__setattr__(self, "closed_inner_side", is_fin)
        self._validate_sections()
        _require_finite(f"wing '{self.name}'", rx=self.rx, ry=self.ry, structural_mass=self.structural_mass)
        if self.structural_mass < 0.0:
            raise ValueError(f"wing '{self.name}': structural_mass must be >= 0")

    def _validate_sections(self) -> None:
        if len(self.sections) < 2:
            raise ValueError(f"wing '{self.name}': needs at least 2 sections (root and tip)")
        positions = [section.y for section in self.sections]
        if positions[0] != 0.0 or any(b - a <= MIN_SECTION_GAP for a, b in zip(positions, positions[1:])):
            raise ValueError(
                f"wing '{self.name}': section y must start at 0 and increase towards the tip "
                f"by more than {MIN_SECTION_GAP} m"
            )
        if self.symmetric and any(section.left_foil is not None for section in self.sections):
            raise ValueError(f"wing '{self.name}': a symmetric wing cannot have a separate left_foil")

    def to_core(self) -> WingInput:
        """Plain record for the core builder."""
        record = WingInput()
        record.name, record.type, record.position = self.name, self.type.value, _vector(self.position)
        record.rx, record.ry = self.rx, self.ry
        record.symmetric = self.symmetric
        record.two_sided = bool(self.two_sided)
        record.closed_inner_side = bool(self.closed_inner_side)
        record.tip_strips, record.structural_mass = self.tip_strips, self.structural_mass
        record.sections = [section.to_core() for section in self.sections]
        record.point_masses = [mass.to_core() for mass in self.point_masses]
        return record


def build_plane(
    name: str,
    wings: Sequence[WingSpec],
    point_masses: Sequence[PointMass] = (),
    thick_surfaces: bool = False,
) -> Plane:
    """Create a plane in the core from wing descriptions and build its triangular mesh.

    The plane is built once; to change the geometry, build a new plane under another name. The
    foils referenced by the sections must exist. There is no fuselage builder yet: planes with a
    fuselage come from XML (``Plane.from_xml``) or a project file.

    Args:
        name: Unique plane name.
        wings: Wings in order; the first main wing defines the reference dimensions.
        point_masses: Masses in plane coordinates, in addition to the wing masses.
        thick_surfaces: Mesh for thick-surface (panel) instead of thin-surface (VLM) analyses;
            must match the polars run on the plane.

    Returns:
        Handle to the new plane.

    Raises:
        ValueError: If a description is invalid, a foil is missing or the name is taken.
    """
    return _build_plane(
        name,
        [wing.to_core() for wing in wings],
        [mass.to_core() for mass in point_masses],
        thick_surfaces,
    )
