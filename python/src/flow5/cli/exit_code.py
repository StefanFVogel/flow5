"""Exit codes of the ``flow5`` command and the errors that lead to them."""

from enum import IntEnum


class ExitCode(IntEnum):
    """Process exit codes; results are still written for ``MISSING_POINTS``.

    ``FAILURE`` covers core errors and results that cannot be written; ``INPUT_ERROR`` only input files.
    """

    OK = 0
    FAILURE = 1
    USAGE_ERROR = 2
    INPUT_ERROR = 3
    MISSING_POINTS = 4
    NO_TRIM = 5


class UsageError(ValueError):
    """Arguments that do not fit the input, e.g. an unknown polar name (exit code 2)."""


class NoTrimError(ValueError):
    """The core found no trimmed state for the requested condition (exit code 5)."""


class OutputError(Exception):
    """A result or converted file cannot be written (exit code 1)."""
