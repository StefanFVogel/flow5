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

def reset() -> None:
    """Delete all objects in the database; existing handles become invalid."""
