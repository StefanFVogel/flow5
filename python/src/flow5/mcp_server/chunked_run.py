"""Long core runs split into steps: progress after each step, time limit and cancellation between steps."""

import time
from collections.abc import Callable, Sequence

import anyio.to_thread
from mcp.server.mcpserver import Context

TIMEOUT = "timeout"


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


def chunks[T](values: Sequence[T], count: int) -> list[list[T]]:
    """Split ``values`` into at most ``count`` consecutive chunks of nearly equal size."""
    size = -(-len(values) // count)
    return [list(values[start : start + size]) for start in range(0, len(values), size)]
