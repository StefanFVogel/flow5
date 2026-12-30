"""Server-side state of one MCP session: core handles by ID and copies of all results."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field

from flow5 import FlightState, Foil, Plane, PlanePolar, ProjectContents, reset

ResultTable = dict[str, list[float]]


@dataclass(frozen=True)
class StoredResult:
    """A finished run, copied out of the core so it survives ``reset`` and ``load_project``.

    ``table`` holds one column per quantity (SI, deg); ``incomplete`` names why a run stopped early
    (``"timeout"``) and is None for complete runs. ``state`` is kept for trim results only, as the
    starting point of time responses.
    """

    result_id: str
    kind: str
    source: str
    table: ResultTable
    incomplete: str | None = None
    state: FlightState | None = None
    notes: tuple[str, ...] = ()

    @property
    def row_count(self) -> int:
        """Number of rows, i.e. computed points."""
        return len(next(iter(self.table.values()), []))


@dataclass
class Flow5Session:
    """Everything one MCP client works with; the core allows one such session per process.

    Core objects are addressed by ID: foils and planes by their unique core name, plane polars by
    ``"<plane>/<polar>"``, results by ``r1, r2, ...``. ``lock`` serialises all tool calls that touch the
    core, because the core database is process-wide and locked during an analysis.
    """

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    foils: dict[str, Foil] = field(default_factory=dict)
    planes: dict[str, Plane] = field(default_factory=dict)
    polars: dict[str, PlanePolar] = field(default_factory=dict)
    results: dict[str, StoredResult] = field(default_factory=dict)
    _next_result: int = 1
    _next_polar: int = 1

    def add_foil(self, foil: Foil) -> Foil:
        """Register a foil under its core name."""
        self.foils[foil.name] = foil
        return foil

    def add_plane(self, plane: Plane) -> Plane:
        """Register a plane under its core name."""
        self.planes[plane.name] = plane
        return plane

    def add_polar(self, polar: PlanePolar) -> str:
        """Register a plane polar and return its ID ``"<plane>/<polar>"``."""
        polar_id = polar_id_of(polar)
        self.polars[polar_id] = polar
        return polar_id

    def plane(self, name: str) -> Plane:
        """The plane named ``name``.

        Raises:
            ValueError: If there is no such plane; the message lists the known ones.
        """
        return _lookup(self.planes, name, "plane")

    def polar(self, polar_id: str) -> PlanePolar:
        """The plane polar with ID ``"<plane>/<polar>"``.

        Raises:
            ValueError: If there is no such polar; the message lists the known IDs.
        """
        return _lookup(self.polars, polar_id, "polar")

    def result(self, result_id: str) -> StoredResult:
        """The stored result ``result_id``.

        Raises:
            ValueError: If there is no such result; the message lists the known IDs.
        """
        return _lookup(self.results, result_id, "result")

    def unique_polar_name(self, plane: Plane, prefix: str) -> str:
        """A polar name not yet used on ``plane``, e.g. ``"trim 3"``."""
        while f"{plane.name}/{prefix} {self._next_polar}" in self.polars:
            self._next_polar += 1
        name = f"{prefix} {self._next_polar}"
        self._next_polar += 1
        return name

    def store(
        self,
        kind: str,
        source: str,
        table: ResultTable,
        incomplete: str | None = None,
        state: FlightState | None = None,
        notes: tuple[str, ...] = (),
    ) -> StoredResult:
        """Keep a result under a new ID and return it."""
        stored = StoredResult(f"r{self._next_result}", kind, source, table, incomplete, state, notes)
        self._next_result += 1
        self.results[stored.result_id] = stored
        return stored

    def replace_core_objects(self, contents: ProjectContents) -> None:
        """Forget all handles and register the objects of a loaded project; results stay."""
        self.forget_handles()
        for foil in contents.foils:
            self.add_foil(foil)
        for plane in contents.planes:
            self.add_plane(plane)
        for polar in contents.plane_polars:
            self.add_polar(polar)

    def reset(self) -> None:
        """Delete all core objects; stored results stay readable."""
        reset()
        self.forget_handles()

    def overview(self) -> dict[str, object]:
        """IDs of everything in the session."""
        return {
            "foils": sorted(self.foils),
            "planes": sorted(self.planes),
            "polars": sorted(self.polars),
            "results": list(self.results),
        }

    def forget_handles(self) -> None:
        """Drop all handles, e.g. after a failed project load emptied the core database."""
        self.foils.clear()
        self.planes.clear()
        self.polars.clear()


def polar_id_of(polar: PlanePolar) -> str:
    """ID of a plane polar: ``"<plane>/<polar>"`` (polar names are unique per plane only)."""
    return f"{polar.plane_name}/{polar.name}"


def _lookup[T](objects: Mapping[str, T], key: str, kind: str) -> T:
    if key not in objects:
        known = ", ".join(sorted(objects)) or "none"
        raise ValueError(f"unknown {kind} {key!r}; known {kind}s: {known}")
    return objects[key]
