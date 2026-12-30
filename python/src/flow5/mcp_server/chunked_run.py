"""Long core runs split into steps: progress after each step, time limit and cancellation between steps."""

import time
from collections.abc import Callable, Sequence

import anyio
import anyio.from_thread
import anyio.to_thread
from mcp.server.mcpserver import Context

TIMEOUT = "timeout"
CANCELLED = "cancelled"

StepCallback = Callable[[int, int], bool]


class ChunkedRun:
    """Runs blocking core calls one after another in a worker thread.

    A core run cannot be interrupted from Python, so the time limit and a cancellation by the client
    take effect between two steps: the running step finishes, later steps are skipped. Cancellation
    raises the client's cancellation exception after the running step; a time limit marks the run
    incomplete (``stopped == "timeout"``) and keeps what was computed.

    Args:
        context: Tool context used for progress notifications.
        total: Number of steps announced to the client.
        timeout_s: Wall-clock limit in seconds, checked before each step.
    """

    def __init__(self, context: Context, total: int, timeout_s: float) -> None:
        self._context = context
        self._total = total
        self._deadline = time.monotonic() + timeout_s
        self._done = 0
        self.stopped: str | None = None

    async def step[T](self, work: Callable[[], T], message: str) -> T | None:
        """Run one step unless the time limit is reached; None if it was skipped."""
        if self.stopped is not None:
            return None
        if time.monotonic() > self._deadline:
            self.stopped = TIMEOUT
            return None
        result = await anyio.to_thread.run_sync(work)
        self._done += 1
        await self._context.report_progress(self._done, self._total, message)
        return result

    async def steps[T](self, work: Callable[[StepCallback], T], message: str) -> T:
        """Run a core loop that calls back after each of its steps (e.g. ``flow5.sweep_flaps(on_step=...)``).

        The callback reports progress from the worker thread and returns False, which stops the loop,
        once the time limit is reached or the client cancelled the call.
        """
        return await anyio.to_thread.run_sync(work, self._on_step(message))

    def _on_step(self, message: str) -> StepCallback:
        def on_step(done: int, total: int) -> bool:
            self._done = done
            if _cancelled():
                self.stopped = CANCELLED
                return False
            anyio.from_thread.run(self._context.report_progress, done, total, message)
            if time.monotonic() > self._deadline:
                self.stopped = TIMEOUT
            return self.stopped is None

        return on_step


def _cancelled() -> bool:
    try:
        anyio.from_thread.check_cancelled()
    except anyio.get_cancelled_exc_class():
        return True
    return False


def chunks[T](values: Sequence[T], count: int) -> list[list[T]]:
    """Split ``values`` into at most ``count`` consecutive chunks of nearly equal size."""
    size = -(-len(values) // count)
    return [list(values[start : start + size]) for start in range(0, len(values), size)]
