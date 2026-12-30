"""Finding a control interval that contains a trim target, by scanning type 7 runs."""

from dataclasses import dataclass

from flow5 import FlightState, TrimSolver
from flow5.flight_state import TrimTarget
from flow5.mcp_server.chunked_run import ChunkedRun

REFINE_LEVELS = 3
REFINE_STEPS = 4


@dataclass(frozen=True)
class ScanPoint:
    """One scanned control value and its trimmed state (None: the core found no trim there)."""

    control: float
    state: FlightState | None


class TrimScan:
    """Scans control values of a type 7 polar until two trimmed neighbours bracket the target.

    The target quantity can change steeply next to the end of the trimmable range (the flying wing
    reaches 15 m/s between +0 and +0.5 deg while +2 deg has no trim). If the coarse grid finds no
    bracket, the interval between the last trimmed and the first untrimmed value is subdivided, up
    to ``REFINE_LEVELS`` times.

    Args:
        solver: Trim solver of the polar.
        target: Quantity and value to reach.
        run: Step runner (progress, time limit) of the tool call.
    """

    def __init__(self, solver: TrimSolver, target: TrimTarget, run: ChunkedRun) -> None:
        self._solver = solver
        self._target = target
        self._run = run
        self.points: list[ScanPoint] = []

    async def bracket(self, grid: list[float]) -> tuple[float, float] | None:
        """Control interval with the target inside; None if not found (or the time limit stopped the scan)."""
        await self._scan(grid)
        for _ in range(REFINE_LEVELS):
            found = self._find_bracket()
            if found is not None or self._run.stopped:
                return found
            edges = self._trim_edges()
            if not edges:
                return None
            for low, high in edges:
                step = (high - low) / REFINE_STEPS
                await self._scan([low + step * i for i in range(1, REFINE_STEPS)])
        return self._find_bracket()

    def reachable_summary(self, quantity: str) -> str:
        """Values of ``quantity`` at the scanned controls, for an error message the client can act on."""
        trimmed = [f"{p.control:g}: {self._target.of(p.state.point):.4g}" for p in self._sorted() if p.state]
        untrimmed = [f"{p.control:g}" for p in self._sorted() if p.state is None]
        text = f"{quantity} at control " + (", ".join(trimmed) or "none trimmed")
        return text + (f"; no trim at control {', '.join(untrimmed)}" if untrimmed else "")

    async def _scan(self, controls: list[float]) -> None:
        for control in controls:
            state = await self._run.step(lambda c=control: self._state_or_none(c), f"trim scan at control {control:g}")
            if self._run.stopped:
                return
            self.points.append(ScanPoint(control, state))

    def _state_or_none(self, control: float) -> FlightState | None:
        try:
            return self._solver.state_at(control)
        except ValueError:
            return None

    def _sorted(self) -> list[ScanPoint]:
        return sorted(self.points, key=lambda point: point.control)

    def _error(self, point: ScanPoint) -> float | None:
        return None if point.state is None else self._target.of(point.state.point) - self._target.value

    def _find_bracket(self) -> tuple[float, float] | None:
        points = self._sorted()
        for left, right in zip(points, points[1:]):
            low, high = self._error(left), self._error(right)
            if low is not None and high is not None and low * high <= 0.0:
                return left.control, right.control
        return None

    def _trim_edges(self) -> list[tuple[float, float]]:
        points = self._sorted()
        return [
            (left.control, right.control)
            for left, right in zip(points, points[1:])
            if (left.state is None) != (right.state is None)
        ]
