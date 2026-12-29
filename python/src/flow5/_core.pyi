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
    def from_dat(path: str, name: str | None = None) -> Foil:
        """
        Load a foil from a Selig-format .dat file and store it in the database.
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
    def reynolds(self) -> float: ...

    @property
    def size(self) -> int: ...

    def data(self) -> dict[str, Annotated[NDArray[numpy.float64], dict(shape=(None,))]]:
        """Polar results as a dict of 1-D numpy arrays, sorted by alpha [deg]."""

    def export_csv(self) -> str:
        """Polar header and results in flow5's CSV export format."""

    def __repr__(self) -> str: ...

def run_xfoil(polar: Polar, alpha_ranges: Sequence[tuple[float, float, float]]) -> str:
    """
    Run an XFoil analysis over (start, end, step) alpha ranges [deg]; the sweep direction follows start->end, step is used as a magnitude (as in the core). Results are stored in the polar. Releases the GIL while running. Returns the XFoil log.
    """

def foil_names() -> list[str]:
    """Names of all foils in the database."""

class PlaneOpp:
    """Results of one plane operating point (SI units, angles in deg)."""

    @property
    def alpha(self) -> float: ...

    @property
    def ctrl(self) -> float: ...

    @property
    def velocity(self) -> float:
        """Freestream speed [m/s]."""

    @property
    def cl(self) -> float: ...

    @property
    def cd(self) -> float: ...

    @property
    def cm(self) -> float: ...

    @property
    def flap_moments(self) -> list[list[float]]:
        """
        Hinge moments [N.m] per wing and flap (left to right tip); > 0 pushes the trailing edge down.
        """

    def __repr__(self) -> str: ...

class Plane:
    """Handle to a plane stored in the process-wide object database."""

    @staticmethod
    def from_xml(path: str, name: str | None = None, thick_surfaces: bool = False) -> Plane:
        """
        Read a plane with the existing XML reader and build its triangular mesh. The foils it references must already exist.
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

    def mesh_fuse(self, wings: Sequence[int], n_curvature: int, min_size: float, max_size: float) -> str:
        """
        Replace the fuselage mesh with a Gmsh mesh conforming to the given wings (indexes in file order); call before the first run. Releases the GIL while meshing. Returns the meshing log.
        """

    def __repr__(self) -> str: ...

class PlanePolar:
    """Handle to a plane polar stored in the process-wide database."""

    @staticmethod
    def from_xml(path: str, plane: Plane, name: str | None = None) -> PlanePolar:
        """
        Read an analysis definition with the existing XML reader and attach it to the plane (the plane name in the file is ignored).
        """

    @property
    def name(self) -> str: ...

    @property
    def plane_name(self) -> str: ...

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

def run_plane(plane: Plane, polar: PlanePolar, alphas: Sequence[float], max_threads: int = 1) -> list[PlaneOpp]:
    """
    Run a panel analysis of the plane at the given angles of attack [deg]. Results are stored in the polar and returned per operating point; points that fail are missing. Releases the GIL while running.
    """

def plane_names() -> list[str]:
    """Names of all planes in the database."""

def reset() -> None:
    """Delete all objects in the database; existing handles become invalid."""
