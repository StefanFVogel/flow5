"""
Low-level bindings to the flow5 C++ core (one object database per process).
"""

from collections.abc import Sequence
from typing import Annotated

import numpy
from numpy.typing import NDArray


class Foil:
    """Handle to a foil stored in the process-wide object database."""

    @staticmethod
    def naca(digits: int, panels: int = 100, name: str | None = None) -> Foil:
        """Create a NACA 4- or 5-digit foil and store it in the database."""

    @staticmethod
    def find(name: str) -> Foil:
        """Handle to an existing foil of the database by name."""

    @staticmethod
    def from_dat(path: str, name: str | None = None) -> Foil:
        """
        Load a foil from a .dat file (Selig or Lednicer format, either orientation) and store it in the database.
        """

    @property
    def name(self) -> str: ...

    @property
    def coordinates(self) -> Annotated[NDArray[numpy.float64], dict(shape=(None, None))]:
        """Panel node coordinates as an (n, 2) array of x/c, y/c."""

    @property
    def max_thickness(self) -> float: ...

    @property
    def has_te_flap(self) -> bool: ...

    def repanel(self, panels: int, bunching: float) -> None:
        """
        Redistribute the panel nodes; call before creating polars or planes that use the foil.
        """

    def set_te_flap(self, x_hinge: float, y_hinge: float = 0.5) -> None:
        """
        Add a trailing-edge flap hinge (x/c, fraction of thickness). The deflection is set on the polar; a wing panel carries a flap only if the foils at both of its ends have one.
        """

    def set_le_flap(self, x_hinge: float, y_hinge: float = 0.5) -> None:
        """
        Add a leading-edge flap hinge (x/c, fraction of thickness); used by 2D analyses only, 3D analyses ignore leading-edge flaps.
        """

    @property
    def te_hinge(self) -> tuple[float, float] | None:
        """Trailing-edge hinge (x/c, fraction of thickness), None without flap."""

    @property
    def le_hinge(self) -> tuple[float, float] | None:
        """Leading-edge hinge (x/c, fraction of thickness), None without flap."""

    @staticmethod
    def interpolate(first: Foil, second: Foil, fraction: float, name: str) -> Foil:
        """
        Create a foil whose camber line and thickness are blended from two foils (fraction 0: first, 1: second). The result has no hinges.
        """

    def to_dat(self) -> str:
        """Foil coordinates in Selig .dat format (name line, then x y per node)."""

    def properties(self, long_form: bool = False) -> str: ...

    def __repr__(self) -> str: ...

class Polar:
    """Handle to a foil polar stored in the process-wide object database."""

    @staticmethod
    def fixed_speed(foil: Foil, name: str, reynolds: float, mach: float = 0.0, ncrit: float = 9.0, xtr_top: float = 1.0, xtr_bot: float = 1.0) -> Polar:
        """Create a type-1 (fixed Reynolds number) polar for a foil."""

    @property
    def name(self) -> str: ...

    @property
    def foil_name(self) -> str: ...

    @property
    def reynolds(self) -> float:
        """
        Re (types 1, 6), Re.sqrt(CL) (type 2), Re.CL (type 3); not used by type 4.
        """

    @property
    def type(self) -> int:
        """Polar type 1, 2, 3, 4 or 6."""

    @property
    def alpha(self) -> float:
        """Angle of attack [deg] of type 4 and 6 polars."""

    @property
    def flap_angle(self) -> float:
        """Trailing-edge flap angle [deg] of type 1 to 4 polars."""

    @property
    def size(self) -> int: ...

    def data(self) -> dict[str, Annotated[NDArray[numpy.float64], dict(shape=(None,))]]:
        """Polar results as a dict of 1-D numpy arrays, sorted by alpha [deg]."""

    def export_csv(self) -> str:
        """Polar header and results in flow5's CSV export format."""

    def __repr__(self) -> str: ...

def make_foil_polar(foil: Foil, name: str, type: int, reynolds: float, alpha: float, mach: float, ncrit: float, xtr_top: float, xtr_bot: float, flap_angle: float) -> Polar:
    """
    Create a foil polar of type 1, 2, 3, 4 or 6; use flow5.create_foil_polar.
    """

def run_xfoil(polar: Polar, alpha_ranges: Sequence[tuple[float, float, float]], cl_sequence: bool = False) -> str:
    """
    Run an XFoil analysis over (start, end, step) ranges of the running variable: alpha [deg] or, with cl_sequence, CL (types 1-3), Re (type 4), flap angle [deg] (type 6). The sweep direction follows start->end, step is used as a magnitude (as in the core). Results are stored in the polar. Releases the GIL while running. Returns the XFoil log.
    """

def run_foil_polar(polar: Polar, ranges: Sequence[tuple[float, float, float]], cl_sequence: bool) -> tuple[str, bool]:
    """
    As run_xfoil; returns (log, errors), errors: points failed or the core stopped the run early. Use flow5.run_foil.
    """

def foil_names() -> list[str]:
    """Names of all foils in the database."""

class SectionInput:
    """Plain wing section record for build_plane (use flow5.Section)."""

    def __init__(self) -> None: ...

    @property
    def y(self) -> float: ...

    @y.setter
    def y(self, arg: float, /) -> None: ...

    @property
    def chord(self) -> float: ...

    @chord.setter
    def chord(self, arg: float, /) -> None: ...

    @property
    def offset(self) -> float: ...

    @offset.setter
    def offset(self, arg: float, /) -> None: ...

    @property
    def dihedral(self) -> float: ...

    @dihedral.setter
    def dihedral(self, arg: float, /) -> None: ...

    @property
    def twist(self) -> float: ...

    @twist.setter
    def twist(self, arg: float, /) -> None: ...

    @property
    def nx(self) -> int: ...

    @nx.setter
    def nx(self, arg: int, /) -> None: ...

    @property
    def ny(self) -> int: ...

    @ny.setter
    def ny(self, arg: int, /) -> None: ...

    @property
    def x_distribution(self) -> str: ...

    @x_distribution.setter
    def x_distribution(self, arg: str, /) -> None: ...

    @property
    def y_distribution(self) -> str: ...

    @y_distribution.setter
    def y_distribution(self, arg: str, /) -> None: ...

    @property
    def left_foil(self) -> str: ...

    @left_foil.setter
    def left_foil(self, arg: str, /) -> None: ...

    @property
    def right_foil(self) -> str: ...

    @right_foil.setter
    def right_foil(self, arg: str, /) -> None: ...

class PointMassInput:
    """Plain point mass record for build_plane (use flow5.PointMass)."""

    def __init__(self) -> None: ...

    @property
    def mass(self) -> float: ...

    @mass.setter
    def mass(self, arg: float, /) -> None: ...

    @property
    def position(self) -> tuple[float, float, float]: ...

    @position.setter
    def position(self, arg: tuple[float, float, float], /) -> None: ...

    @property
    def tag(self) -> str: ...

    @tag.setter
    def tag(self, arg: str, /) -> None: ...

class WingInput:
    """Plain wing record for build_plane (use flow5.WingSpec)."""

    def __init__(self) -> None: ...

    @property
    def name(self) -> str: ...

    @name.setter
    def name(self, arg: str, /) -> None: ...

    @property
    def type(self) -> str: ...

    @type.setter
    def type(self, arg: str, /) -> None: ...

    @property
    def position(self) -> tuple[float, float, float]: ...

    @position.setter
    def position(self, arg: tuple[float, float, float], /) -> None: ...

    @property
    def rx(self) -> float: ...

    @rx.setter
    def rx(self, arg: float, /) -> None: ...

    @property
    def ry(self) -> float: ...

    @ry.setter
    def ry(self, arg: float, /) -> None: ...

    @property
    def symmetric(self) -> bool: ...

    @symmetric.setter
    def symmetric(self, arg: bool, /) -> None: ...

    @property
    def two_sided(self) -> bool: ...

    @two_sided.setter
    def two_sided(self, arg: bool, /) -> None: ...

    @property
    def closed_inner_side(self) -> bool: ...

    @closed_inner_side.setter
    def closed_inner_side(self, arg: bool, /) -> None: ...

    @property
    def tip_strips(self) -> int: ...

    @tip_strips.setter
    def tip_strips(self, arg: int, /) -> None: ...

    @property
    def structural_mass(self) -> float: ...

    @structural_mass.setter
    def structural_mass(self, arg: float, /) -> None: ...

    @property
    def sections(self) -> list[SectionInput]: ...

    @sections.setter
    def sections(self, arg: Sequence[SectionInput], /) -> None: ...

    @property
    def point_masses(self) -> list[PointMassInput]: ...

    @point_masses.setter
    def point_masses(self, arg: Sequence[PointMassInput], /) -> None: ...

class FrameInput:
    """Plain fuselage frame record for build_plane (use flow5.Frame)."""

    def __init__(self) -> None: ...

    @property
    def x(self) -> float: ...

    @x.setter
    def x(self, arg: float, /) -> None: ...

    @property
    def points(self) -> list[tuple[float, float]]: ...

    @points.setter
    def points(self, arg: Sequence[tuple[float, float]], /) -> None: ...

    @property
    def x_panels(self) -> int: ...

    @x_panels.setter
    def x_panels(self, arg: int, /) -> None: ...

    @property
    def angle(self) -> float: ...

    @angle.setter
    def angle(self, arg: float, /) -> None: ...

class FuseInput:
    """Plain NURBS fuselage record for build_plane (use flow5.FuseSpec)."""

    def __init__(self) -> None: ...

    @property
    def name(self) -> str: ...

    @name.setter
    def name(self, arg: str, /) -> None: ...

    @property
    def position(self) -> tuple[float, float, float]: ...

    @position.setter
    def position(self, arg: tuple[float, float, float], /) -> None: ...

    @property
    def x_panels(self) -> int: ...

    @x_panels.setter
    def x_panels(self, arg: int, /) -> None: ...

    @property
    def hoop_panels(self) -> int: ...

    @hoop_panels.setter
    def hoop_panels(self, arg: int, /) -> None: ...

    @property
    def u_degree(self) -> int: ...

    @u_degree.setter
    def u_degree(self, arg: int, /) -> None: ...

    @property
    def v_degree(self) -> int: ...

    @v_degree.setter
    def v_degree(self, arg: int, /) -> None: ...

    @property
    def u_edge_weight(self) -> float: ...

    @u_edge_weight.setter
    def u_edge_weight(self, arg: float, /) -> None: ...

    @property
    def v_edge_weight(self) -> float: ...

    @v_edge_weight.setter
    def v_edge_weight(self, arg: float, /) -> None: ...

    @property
    def bunch_amplitude(self) -> float: ...

    @bunch_amplitude.setter
    def bunch_amplitude(self, arg: float, /) -> None: ...

    @property
    def bunch_distribution(self) -> float: ...

    @bunch_distribution.setter
    def bunch_distribution(self, arg: float, /) -> None: ...

    @property
    def structural_mass(self) -> float: ...

    @structural_mass.setter
    def structural_mass(self, arg: float, /) -> None: ...

    @property
    def frames(self) -> list[FrameInput]: ...

    @frames.setter
    def frames(self, arg: Sequence[FrameInput], /) -> None: ...

    @property
    def point_masses(self) -> list[PointMassInput]: ...

    @point_masses.setter
    def point_masses(self, arg: Sequence[PointMassInput], /) -> None: ...

class Flap:
    """
    Trailing-edge flap of a plane, in the core's order (per wing, left to right tip).
    """

    @property
    def wing(self) -> int:
        """Wing index (file or build order)."""

    @property
    def index(self) -> int:
        """Flap index on the wing, 0 = leftmost."""

    @property
    def name(self) -> str:
        """Core name '<wing>_flap_<n>', n counted from 1."""

    @property
    def side(self) -> str:
        """
        'left' or 'right' half of a two-sided wing, 'single' on a single-sided wing (e.g. a fin).
        """

    def __repr__(self) -> str: ...

def plane_inputs(plane: Plane) -> tuple[list[WingInput], list[PointMassInput], FuseInput | None]:
    """
    Wing, point mass and NURBS fuselage records of a plane (fuselage None if it has none), as passed to build_plane (case export).
    """

def build_plane(name: str, wings: Sequence[WingInput], point_masses: Sequence[PointMassInput], thick_surfaces: bool = False, fuse: FuseInput | None = None) -> Plane:
    """
    Build a plane from wing records and an optional NURBS fuselage record with the core's builders and mesh it (triangular). The foils must already exist. Prefer flow5.build_plane, which takes flow5.WingSpec and flow5.FuseSpec objects.
    """

class Plane:
    """Handle to a plane stored in the process-wide object database."""

    @staticmethod
    def from_xml(path: str, name: str | None = None, thick_surfaces: bool = False) -> Plane:
        """
        Read a plane with the existing XML reader and build its triangular mesh. The foils it references must already exist.
        """

    def to_xml(self, path: str) -> None:
        """
        Write the plane with the existing XML writer (as the GUI's export). Foils are referenced by name; each foil is also saved as '<foil name>.dat' next to the XML, replacing existing files (foil names must be plain file names). Hinges are not part of either file, use save_project to keep them.
        """

    @property
    def name(self) -> str: ...

    @property
    def thick_surfaces(self) -> bool: ...

    @property
    def projected_span(self) -> float: ...

    @property
    def projected_area(self) -> float: ...

    @property
    def mac(self) -> float: ...

    @property
    def total_mass(self) -> float: ...

    @property
    def cog(self) -> tuple[float, float, float]: ...

    @property
    def flap_counts(self) -> list[int]:
        """Number of trailing-edge flaps per wing."""

    @property
    def flaps(self) -> list[Flap]:
        """Trailing-edge flaps in the core's order (per wing, left to right tip)."""

    @property
    def wing_names(self) -> list[str]:
        """Wing names in build or file order."""

    def mesh_fuse(self, wings: Sequence[int], n_curvature: int, min_size: float, max_size: float, discard_results: bool = False) -> str:
        """
        Replace the fuselage mesh with a Gmsh mesh conforming to the given wings (indexes in file order). If the plane has results, raises RuntimeError unless discard_results=True, which deletes the operating points and polar data of all its polars (as the GUI does); the polar definitions stay and can be changed again. Releases the GIL while meshing. Returns the meshing log.
        """

    def __repr__(self) -> str: ...

class PlanePolar:
    """Handle to a plane polar stored in the process-wide database."""

    @staticmethod
    def from_xml(path: str, plane: Plane, name: str | None = None) -> PlanePolar:
        """
        Read an analysis definition with the existing XML reader and attach it to the plane (the plane name in the file is ignored).
        """

    def to_xml(self, path: str) -> None:
        """
        Write the analysis definition with the existing XML writer (as the GUI's export).
        """

    @property
    def name(self) -> str: ...

    @property
    def plane_name(self) -> str: ...

    @property
    def type(self) -> int:
        """Polar type 1-8 (T1POLAR ... T8POLAR)."""

    @property
    def flap_wing_count(self) -> int:
        """
        Number of wings with flap settings; the core leaves the flaps of further wings at 0.
        """

    @property
    def velocity(self) -> float: ...

    @property
    def thin_surfaces(self) -> bool: ...

    @property
    def viscous(self) -> bool:
        """
        Viscous drag from foil polars; can only be changed before the first run.
        """

    @viscous.setter
    def viscous(self, arg: bool, /) -> None: ...

    @property
    def size(self) -> int: ...

    def flap_angles(self, wing: int) -> list[float]:
        """Flap deflections [deg] of a wing (left to right tip)."""

    def set_flap_angles(self, wing: int, angles: Sequence[float]) -> None:
        """
        Set the flap deflections [deg] of a wing, one per flap from left to right tip, + = trailing edge down. Only before the first run.
        """

    def data(self) -> dict[str, Annotated[NDArray[numpy.float64], dict(shape=(None,))]]:
        """
        Polar results as a dict of 1-D numpy arrays, keyed by flow5's variable names.
        """

    def export_csv(self) -> str:
        """Polar header and results in flow5's text export format."""

    def __repr__(self) -> str: ...

def plane_names() -> list[str]:
    """Names of all planes in the database."""

class PolarInput:
    """Plain plane polar record for create_plane_polar (use flow5.analysis)."""

    def __init__(self) -> None: ...

    @property
    def type(self) -> int: ...

    @type.setter
    def type(self, arg: int, /) -> None: ...

    @property
    def method(self) -> str: ...

    @method.setter
    def method(self, arg: str, /) -> None: ...

    @property
    def thin_surfaces(self) -> bool: ...

    @thin_surfaces.setter
    def thin_surfaces(self, arg: bool, /) -> None: ...

    @property
    def viscous(self) -> bool: ...

    @viscous.setter
    def viscous(self, arg: bool, /) -> None: ...

    @property
    def viscous_on_the_fly(self) -> bool: ...

    @viscous_on_the_fly.setter
    def viscous_on_the_fly(self, arg: bool, /) -> None: ...

    @property
    def transition_at_hinge(self) -> bool: ...

    @transition_at_hinge.setter
    def transition_at_hinge(self, arg: bool, /) -> None: ...

    @property
    def ncrit(self) -> float: ...

    @ncrit.setter
    def ncrit(self, arg: float, /) -> None: ...

    @property
    def xtr_top(self) -> float: ...

    @xtr_top.setter
    def xtr_top(self, arg: float, /) -> None: ...

    @property
    def xtr_bot(self) -> float: ...

    @xtr_bot.setter
    def xtr_bot(self, arg: float, /) -> None: ...

    @property
    def velocity(self) -> float: ...

    @velocity.setter
    def velocity(self, arg: float, /) -> None: ...

    @property
    def alpha(self) -> float: ...

    @alpha.setter
    def alpha(self, arg: float, /) -> None: ...

    @property
    def beta(self) -> float: ...

    @beta.setter
    def beta(self, arg: float, /) -> None: ...

    @property
    def phi(self) -> float: ...

    @phi.setter
    def phi(self, arg: float, /) -> None: ...

    @property
    def density(self) -> float: ...

    @density.setter
    def density(self, arg: float, /) -> None: ...

    @property
    def kinematic_viscosity(self) -> float: ...

    @kinematic_viscosity.setter
    def kinematic_viscosity(self, arg: float, /) -> None: ...

    @property
    def ground_effect(self) -> bool: ...

    @ground_effect.setter
    def ground_effect(self, arg: bool, /) -> None: ...

    @property
    def ground_height(self) -> float: ...

    @ground_height.setter
    def ground_height(self, arg: float, /) -> None: ...

    @property
    def reference(self) -> str: ...

    @reference.setter
    def reference(self, arg: str, /) -> None: ...

    @property
    def reference_area(self) -> float: ...

    @reference_area.setter
    def reference_area(self, arg: float, /) -> None: ...

    @property
    def reference_span(self) -> float: ...

    @reference_span.setter
    def reference_span(self, arg: float, /) -> None: ...

    @property
    def reference_chord(self) -> float: ...

    @reference_chord.setter
    def reference_chord(self, arg: float, /) -> None: ...

    @property
    def include_other_wing_areas(self) -> bool: ...

    @include_other_wing_areas.setter
    def include_other_wing_areas(self, arg: bool, /) -> None: ...

    @property
    def plane_inertia(self) -> bool: ...

    @plane_inertia.setter
    def plane_inertia(self, arg: bool, /) -> None: ...

    @property
    def mass(self) -> float: ...

    @mass.setter
    def mass(self, arg: float, /) -> None: ...

    @property
    def cog(self) -> tuple[float, float, float]: ...

    @cog.setter
    def cog(self, arg: tuple[float, float, float], /) -> None: ...

    @property
    def inertia_tensor(self) -> tuple[float, float, float, float]: ...

    @inertia_tensor.setter
    def inertia_tensor(self, arg: tuple[float, float, float, float], /) -> None: ...

    @property
    def flap_angles(self) -> list[list[float]]: ...

    @flap_angles.setter
    def flap_angles(self, arg: Sequence[Sequence[float]], /) -> None: ...

    @property
    def avl_controls(self) -> list[tuple[str, list[float]]]: ...

    @avl_controls.setter
    def avl_controls(self, arg: Sequence[tuple[str, Sequence[float]]], /) -> None: ...

    @property
    def operating_ranges(self) -> list[tuple[float, float]]: ...

    @operating_ranges.setter
    def operating_ranges(self, arg: Sequence[tuple[float, float]], /) -> None: ...

    @property
    def inertia_ranges(self) -> list[tuple[float, float]]: ...

    @inertia_ranges.setter
    def inertia_ranges(self, arg: Sequence[tuple[float, float]], /) -> None: ...

    @property
    def angle_ranges(self) -> list[list[tuple[float, float]]]: ...

    @angle_ranges.setter
    def angle_ranges(self, arg: Sequence[Sequence[tuple[float, float]]], /) -> None: ...

class StabilityResult:
    """
    Type 7 results: derivatives (SI), state matrices and modes of the trimmed point.
    """

    @property
    def derivatives(self) -> dict[str, float]:
        """
        Dimensional (Xu ... Nr) and non-dimensional (CXu ... Cnr) stability derivatives.
        """

    @property
    def control_names(self) -> list[str]: ...

    @property
    def control_derivatives(self) -> list[dict[str, float]]:
        """
        Per AVL control: dimensional Xde ... Nde [per control unit] and non-dimensional CXe ... CNe.
        """

    @property
    def eigenvalues(self) -> list[complex]:
        """4 longitudinal, then 4 lateral modes [1/s]."""

    @property
    def eigenvectors(self) -> list[list[complex]]:
        """Per mode: (u, w, q, theta) or (v, p, r, phi)."""

    @property
    def a_long(self) -> list[list[float]]:
        """Longitudinal state matrix for (u, w, q, theta)."""

    @property
    def a_lat(self) -> list[list[float]]:
        """Lateral state matrix for (v, p, r, phi)."""

    @property
    def b_long(self) -> list[list[float]]:
        """Longitudinal control vectors, one per AVL control."""

    @property
    def b_lat(self) -> list[list[float]]:
        """Lateral control vectors, one per AVL control."""

    @property
    def neutral_point_x(self) -> float:
        """Neutral point x position [m]."""

    @property
    def velocity(self) -> float:
        """Trimmed velocity [m/s] of the point."""

class PlaneOpp:
    """Results of one plane operating point (SI units, angles in deg)."""

    @property
    def alpha(self) -> float: ...

    @property
    def beta(self) -> float:
        """
        Sideslip [deg]; type 6 points store the opposite sign of the range (core).
        """

    @property
    def phi(self) -> float: ...

    @property
    def ctrl(self) -> float:
        """Control value (T6: range parameter, T7: control variable)."""

    @property
    def velocity(self) -> float:
        """Freestream speed [m/s]."""

    @property
    def mass(self) -> float:
        """Mass of the operating point [kg]."""

    @property
    def cl(self) -> float: ...

    @property
    def cd(self) -> float: ...

    @property
    def cd_induced(self) -> float: ...

    @property
    def cd_viscous(self) -> float: ...

    @property
    def cy(self) -> float:
        """Side force coefficient."""

    @property
    def croll(self) -> float:
        """Rolling moment coefficient (inviscid)."""

    @property
    def cm(self) -> float: ...

    @property
    def cn(self) -> float:
        """Yawing moment coefficient."""

    @property
    def flap_moments(self) -> list[list[float]]:
        """
        Hinge moments [N.m] per wing and flap (left to right tip); > 0 pushes the trailing edge down.
        """

    @property
    def span(self) -> list[dict[str, Annotated[NDArray[numpy.float64], dict(shape=(None,))]]]:
        """
        Span distributions per wing as dicts of numpy arrays (y [m], chord, cl, cd_induced, ...).
        """

    @property
    def stability(self) -> StabilityResult | None:
        """Type 7 stability results, None for other types."""

    def __repr__(self) -> str: ...

def plane_polar_input(polar: PlanePolar) -> PolarInput:
    """
    Definition of a plane polar as the record create_plane_polar takes (case export); T7 flap_angles are gains.
    """

def create_plane_polar(plane: Plane, name: str, spec: PolarInput) -> PlanePolar:
    """
    Create a plane polar of any type from a plain record. Prefer flow5.create_polar.
    """

def run_plane(plane: Plane, polar: PlanePolar, values: Sequence[float], max_threads: int = 1) -> list[PlaneOpp]:
    """
    Run a plane analysis. values are the polar's running variable: alpha [deg] for types 1-3, velocity [m/s] for type 4, beta [deg] for type 5, the range parameter for type 6, the control value for type 7. Results are stored in the polar and returned per operating point; points that fail are missing. Releases the GIL while running.
    """

def run_plane_points(plane: Plane, polar: PlanePolar, points: Sequence[tuple[float, float, float]], max_threads: int = 1) -> list[PlaneOpp]:
    """
    Run a type 8 plane analysis at (alpha [deg], beta [deg], velocity [m/s]) points. Releases the GIL.
    """

def run_plane_logged(plane: Plane, polar: PlanePolar, values: Sequence[float], max_threads: int = 1) -> tuple[list[PlaneOpp], str]:
    """
    As run_plane; returns (points, log), log: the core's log of the run. Use flow5.run.
    """

def run_plane_points_logged(plane: Plane, polar: PlanePolar, points: Sequence[tuple[float, float, float]], max_threads: int = 1) -> tuple[list[PlaneOpp], str]:
    """As run_plane_points; returns (points, log). Use flow5.run_points."""

MAX_TIME_STEPS: int = 1000000

def forced_response(stability: StabilityResult, control: int, times: Sequence[float], values: Sequence[float], dt: float, steps: int, longitudinal: bool) -> tuple[Annotated[NDArray[numpy.float64], dict(shape=(None,))], Annotated[NDArray[numpy.float64], dict(shape=(None, None))]]:
    """
    Response to the history of one AVL control, given by at least two points (t [s], value) linearly interpolated, 0 before the first and from the last point on; RK4 with steps of dt [s]. Returns (time, state) with steps + 1 samples from t = 0, the state (u, w, q, theta) or (v, p, r, phi) in SI units and rad; stops early once a state exceeds 1e10. Prefer FlightState.forced_response.
    """

def initial_condition_response(stability: StabilityResult, longitudinal: bool, y0: Sequence[float], dt: float, steps: int) -> tuple[Annotated[NDArray[numpy.float64], dict(shape=(None,))], Annotated[NDArray[numpy.float64], dict(shape=(None, None))]]:
    """
    Free response to an initial state perturbation (analytical, steps samples at t = i*dt).
    """

def modal_response(stability: StabilityResult, mode: int, dt: float, steps: int) -> tuple[Annotated[NDArray[numpy.float64], dict(shape=(None,))], Annotated[NDArray[numpy.float64], dict(shape=(None, None))]]:
    """
    Free response starting from the eigenvector of a mode (0-3 longitudinal, 4-7 lateral).
    """

def mode_position(stability: StabilityResult, mode: int, t: float) -> list[float]:
    """
    Position and orientation (x, y, z [m], rx, ry, rz [rad]) for the animation of a mode at time t [s].
    """

class ProjectContents:
    """Handles to the objects of a loaded project."""

    @property
    def foils(self) -> list[Foil]: ...

    @property
    def polars(self) -> list[Polar]: ...

    @property
    def planes(self) -> list[Plane]:
        """Planes built from wings (STL planes are skipped)."""

    @property
    def plane_polars(self) -> list[PlanePolar]:
        """Polars of these planes (external polars skipped)."""

def save_project(path: str) -> None:
    """
    Save all objects (foils with hinges, polars, planes, plane polars with flap settings and results) to a flow5 project file (.fl5), as the GUI does. The core writer reports only a file that cannot be opened, not later write errors.
    """

def load_project(path: str, thick_surfaces: bool = False) -> ProjectContents:
    """
    Replace the database by the objects of a .fl5 project (like reset(): existing handles become invalid). All planes are meshed with thin or thick surfaces as with Plane.from_xml, so only the polars of that mesh type run. A failed load leaves an empty database; the core reader does not detect every truncated file.
    """

def reset() -> None:
    """Delete all objects in the database; existing handles become invalid."""
