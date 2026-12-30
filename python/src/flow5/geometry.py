"""Declarative plane geometry: wings, sections, masses and a NURBS fuselage that build_plane turns into a core plane."""

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from flow5._core import Foil, FrameInput, FuseInput, Plane, PointMassInput, SectionInput, WingInput
from flow5._core import build_plane as _build_plane

DEFAULT_X_PANELS = 12
DEFAULT_Y_PANELS = 10
MIN_SECTION_GAP = 1.0e-4  # m, WingXfl::s_MinSurfaceLength: the core drops shorter strips
DEFAULT_FUSE_X_PANELS = 19  # NURBS mesh panels of the core's default fuselage (FuseXfl::makeDefaultFuse)
DEFAULT_FUSE_HOOP_PANELS = 7
DEFAULT_NURBS_DEGREE = 3
DEFAULT_BUNCH_DISTRIBUTION = 0.5
MIN_FRAMES = 2
MIN_FRAME_POINTS = 2

Vector3 = tuple[float, float, float]
FramePoint = tuple[float, float]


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


def _frame_points(owner: str, points: Sequence[FramePoint]) -> tuple[FramePoint, ...]:
    converted = tuple((float(y), float(z)) for y, z in points)
    if not all(math.isfinite(value) for point in converted for value in point):
        raise ValueError(f"{owner}: points must be finite")
    return converted


@dataclass(frozen=True)
class Frame:
    """Fuselage frame at ``x`` [m]: NURBS control points (y, z) [m] of the right half, from the top to the keel.

    The left half is the mirror image. ``x_panels`` is the number of quad mesh panels from this frame to
    the next, ``angle`` rotates the frame about the y axis [deg].
    """

    x: float
    points: Sequence[FramePoint]
    x_panels: int = 1
    angle: float = 0.0

    def __post_init__(self) -> None:
        owner = f"frame at x={self.x}"
        object.__setattr__(self, "points", _frame_points(owner, self.points))
        _require_finite(owner, x=self.x, angle=self.angle)
        if len(self.points) < MIN_FRAME_POINTS or self.x_panels < 1:
            raise ValueError(f"{owner}: needs at least {MIN_FRAME_POINTS} points and x_panels >= 1")

    def to_core(self) -> FrameInput:
        """Plain record for the core builder."""
        record = FrameInput()
        record.x, record.points, record.x_panels, record.angle = self.x, list(self.points), self.x_panels, self.angle
        return record


@dataclass(frozen=True)
class FuseSpec:
    """NURBS fuselage made of frames from nose to tail, placed at ``position`` [m] in plane coordinates.

    ``x_panels``/``hoop_panels`` set the default triangular mesh along x and around the hoop;
    ``Plane.mesh_fuse`` replaces it with a Gmsh mesh conforming to the wings. ``u_degree`` (along x)
    must be smaller than the number of frames, ``v_degree`` (around the hoop) smaller than the number
    of points per frame. ``bunch_amplitude``/``bunch_distribution`` in [0, 1] bunch the panels along x.
    """

    name: str
    frames: Sequence[Frame]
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
    point_masses: Sequence[PointMass] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("fuselage name must not be empty")
        object.__setattr__(self, "frames", tuple(self.frames))
        object.__setattr__(self, "point_masses", tuple(self.point_masses))
        owner = f"fuselage '{self.name}'"
        _require_finite(owner, structural_mass=self.structural_mass, bunch_amplitude=self.bunch_amplitude)
        if self.structural_mass < 0.0:
            raise ValueError(f"{owner}: structural_mass must be >= 0")
        self._validate_frames(owner)
        self._validate_degrees(owner)

    def _validate_frames(self, owner: str) -> None:
        if len(self.frames) < MIN_FRAMES:
            raise ValueError(f"{owner}: needs at least {MIN_FRAMES} frames (nose and tail)")
        if len({len(frame.points) for frame in self.frames}) != 1:
            raise ValueError(f"{owner}: all frames need the same number of points")
        if any(b.x <= a.x for a, b in itertools.pairwise(self.frames)):
            raise ValueError(f"{owner}: frame x must increase from nose to tail")

    def _validate_degrees(self, owner: str) -> None:
        n_points = len(self.frames[0].points)
        if not (1 <= self.u_degree < len(self.frames) and 1 <= self.v_degree < n_points):
            raise ValueError(
                f"{owner}: requires 1 <= u_degree < {len(self.frames)} frames and 1 <= v_degree < {n_points} points"
            )

    def to_core(self) -> FuseInput:
        """Plain record for the core builder."""
        record = FuseInput()
        record.name, record.position = self.name, _vector(self.position)
        record.x_panels, record.hoop_panels = self.x_panels, self.hoop_panels
        record.u_degree, record.v_degree = self.u_degree, self.v_degree
        record.u_edge_weight, record.v_edge_weight = self.u_edge_weight, self.v_edge_weight
        record.bunch_amplitude, record.bunch_distribution = self.bunch_amplitude, self.bunch_distribution
        record.structural_mass = self.structural_mass
        record.frames = [frame.to_core() for frame in self.frames]
        record.point_masses = [mass.to_core() for mass in self.point_masses]
        return record


def build_plane(
    name: str,
    wings: Sequence[WingSpec],
    point_masses: Sequence[PointMass] = (),
    thick_surfaces: bool = False,
    fuse: FuseSpec | None = None,
) -> Plane:
    """Create a plane in the core from wing and fuselage descriptions and build its triangular mesh.

    The plane is built once; to change the geometry, build a new plane under another name. The
    foils referenced by the sections must exist. The fuselage gets the core's default mesh; call
    ``Plane.mesh_fuse`` before the first run for a mesh conforming to the wings.

    Args:
        name: Unique plane name.
        wings: Wings in order; the first main wing defines the reference dimensions.
        point_masses: Masses in plane coordinates, in addition to the wing and fuselage masses.
        thick_surfaces: Mesh for thick-surface (panel) instead of thin-surface (VLM) analyses;
            must match the polars run on the plane.
        fuse: Optional NURBS fuselage.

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
        fuse.to_core() if fuse is not None else None,
    )
