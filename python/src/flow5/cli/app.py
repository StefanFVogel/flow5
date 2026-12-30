"""Entry point of the ``flow5`` command: argument parser, dispatch and the mapping of errors to exit codes."""

import argparse
import contextlib
import sys
import warnings
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO

from flow5._core import reset
from flow5.analysis import DEFAULT_MAX_THREADS, DEFAULT_NCRIT, MissingPointsWarning
from flow5.cli.commands import CommandHandler, Flow5Commands
from flow5.cli.exit_code import ExitCode, NoTrimError, OutputError
from flow5.cli.result_output import OutputFormat
from flow5.cli.value_lists import parse_bracket, parse_gain, parse_number, parse_range, parse_values
from flow5.serialize import DEFAULT_SUMMARY_ROWS, MIN_SUMMARY_ROWS

PROGRAM = "flow5"
EPILOG = (
    "exit codes: 0 ok, 1 core error or result not writable, 2 usage or case error, 3 input file missing or unreadable, "
    "4 points missing (results written), 5 no trimmed state. Ranges are start:end:step (end included) "
    "or comma lists; write a negative start as --values=-4:8:2."
)
HANDLED_ERRORS = (OutputError, OSError, ImportError, ValueError, RuntimeError)


def main(argv: Sequence[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    """Run ``flow5`` and return its exit code (console script ``flow5``, ``python -m flow5.cli``).

    Args:
        argv: Arguments without the program name (default: ``sys.argv[1:]``).
        stdout: Stream for results and help (default: ``sys.stdout``).
        stderr: Stream for errors, warnings and usage messages (default: ``sys.stderr``).

    Returns:
        An ``ExitCode`` value; the core database is reset before the command runs.
    """
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            args = build_parser().parse_args(argv)
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else ExitCode.USAGE_ERROR
    handler: CommandHandler = args.handler
    commands = Flow5Commands(out, err)
    reset()
    return run_command(lambda: handler(commands, args), err)


def run_command(command: Callable[[], ExitCode], stderr: TextIO) -> ExitCode:
    """Run a command, report errors and warnings on ``stderr`` and turn them into an exit code.

    Args:
        command: The command; returns its own exit code.
        stderr: Stream for ``error: ...`` and ``warning: ...`` lines.

    Returns:
        The command's code, the code of a handled error, or ``MISSING_POINTS`` if it succeeded but
        a ``MissingPointsWarning`` was raised.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            code = command()
        except HANDLED_ERRORS as error:
            stderr.write(f"error: {error}\n")
            code = _error_code(error)
    stderr.writelines(f"warning: {warning.message}\n" for warning in caught)
    missing = any(issubclass(warning.category, MissingPointsWarning) for warning in caught)
    return ExitCode.MISSING_POINTS if missing and code == ExitCode.OK else code


def _error_code(error: Exception) -> ExitCode:
    if isinstance(error, NoTrimError):
        return ExitCode.NO_TRIM
    if isinstance(error, OutputError):
        return ExitCode.FAILURE
    if isinstance(error, OSError):
        return ExitCode.INPUT_ERROR
    if isinstance(error, RuntimeError):
        return ExitCode.FAILURE
    return ExitCode.USAGE_ERROR


def build_parser() -> argparse.ArgumentParser:
    """Parser of all sub-commands; each sets ``handler`` to its ``Flow5Commands`` method."""
    parser = argparse.ArgumentParser(prog=PROGRAM, description="flow5 analyses from the shell.", epilog=EPILOG)
    groups = parser.add_subparsers(dest="group", required=True)
    output = _output_options()
    _add_foil_commands(groups.add_parser("foil", help="foil analyses (XFoil)"), output)
    _add_plane_commands(groups.add_parser("plane", help="plane analyses"), output)
    convert = groups.add_parser(
        "convert", help="case file <-> .fl5 project, or case file to an explicit case", epilog=EPILOG
    )
    convert.add_argument("input", type=Path, help="case file (.json/.yaml/.yml) or project (.fl5)")
    convert.add_argument("output", type=Path, help="case file (.json/.yaml/.yml) or project (.fl5)")
    convert.add_argument("--plane", help="plane of a project with several planes")
    convert.add_argument(
        "--foil-dir", type=Path, help="folder for foils written as .dat (default: folder of the output)"
    )
    convert.add_argument("--thick-surfaces", action="store_true", help="read a project with thick surfaces")
    convert.add_argument("--overwrite", action="store_true", help="replace the output and changed .dat files")
    convert.set_defaults(handler=Flow5Commands.convert)
    return parser


def _add_foil_commands(parser: argparse.ArgumentParser, output: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="command", required=True)
    polar = commands.add_parser("polar", parents=[output], help="type 1 polar (fixed Re)", epilog=EPILOG)
    polar.add_argument("input", type=Path, help="case file with foils (.json/.yaml/.yml) or a .dat file")
    polar.add_argument("--foil", help="foil of a case with several foils")
    polar.add_argument("--reynolds", "--re", type=parse_number, required=True, help="Reynolds number")
    polar.add_argument("--mach", type=parse_number, default=0.0, help="Mach number (default 0)")
    polar.add_argument(
        "--ncrit", type=parse_number, default=DEFAULT_NCRIT, help=f"transition N (default {DEFAULT_NCRIT:g})"
    )
    polar.add_argument("--xtr-top", type=parse_number, default=1.0, help="forced transition, top [x/c]")
    polar.add_argument("--xtr-bot", type=parse_number, default=1.0, help="forced transition, bottom [x/c]")
    polar.add_argument("--flap-angle", type=parse_number, default=0.0, help="trailing-edge flap [deg], needs a hinge")
    polar.add_argument("--name", help="polar name (default: 'T1 Re <reynolds>')")
    sequence = polar.add_mutually_exclusive_group(required=True)
    sequence.add_argument("--alpha", type=parse_range, help="alpha range start:end:step [deg]")
    sequence.add_argument("--cl", type=parse_range, help="CL range start:end:step")
    polar.set_defaults(handler=Flow5Commands.foil_polar)


def _add_plane_commands(parser: argparse.ArgumentParser, output: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="command", required=True)
    model = _model_options()
    analyze = commands.add_parser("analyze", parents=[model, output], help="run a polar (T1-T7)", epilog=EPILOG)
    analyze.add_argument("--polar", help="polar name (default: the only T1-T7 polar)")
    analyze.add_argument("--values", "--alpha", type=parse_values, required=True, help="running variable values")
    analyze.set_defaults(handler=Flow5Commands.plane_analyze)
    sweep = commands.add_parser(
        "sweep-flaps", parents=[model, output], help="one polar per flap deflection", epilog=EPILOG
    )
    sweep.add_argument("--polar", help="T1-T5 polar the sweep starts from (default: the only one)")
    gains = sweep.add_mutually_exclusive_group(required=True)
    gains.add_argument("--mix", help="mix of the case (T7 controls of a project) giving the flap gains")
    gains.add_argument("--gain", type=parse_gain, action="append", help="flap gain NAME=VALUE, repeatable")
    sweep.add_argument("--deflections", type=parse_values, required=True, help="deflections [deg]")
    sweep.add_argument("--values", "--alpha", type=parse_values, required=True, help="running variable values")
    sweep.set_defaults(handler=Flow5Commands.plane_sweep_flaps)
    _add_trim_command(commands.add_parser, model, output)


def _add_trim_command(
    add_parser: Callable[..., argparse.ArgumentParser],
    model: argparse.ArgumentParser,
    output: argparse.ArgumentParser,
) -> None:
    trim = add_parser("trim", parents=[model, output], help="trimmed state of a T7 polar", epilog=EPILOG)
    trim.add_argument("--polar", help="T7 polar (default: the only one)")
    condition = trim.add_mutually_exclusive_group(required=True)
    condition.add_argument("--control", type=parse_number, help="control value of the polar")
    condition.add_argument("--velocity", type=parse_number, help="target speed [m/s]")
    condition.add_argument("--cl", dest="target_cl", type=parse_number, help="target lift coefficient")
    condition.add_argument("--alpha", dest="target_alpha", type=parse_number, help="target angle of attack [deg]")
    trim.add_argument("--bracket", type=parse_bracket, help="control interval low:high searched for a target")
    trim.set_defaults(handler=Flow5Commands.plane_trim)


def _model_options() -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("input", type=Path, help="case file (.json/.yaml/.yml) or project (.fl5)")
    options.add_argument("--plane", help="plane of a project with several planes")
    options.add_argument(
        "--thick-surfaces", action="store_true", help="mesh a project with thick surfaces (only its thick polars run)"
    )
    options.add_argument("--threads", type=_positive_int, default=DEFAULT_MAX_THREADS, help="threads per run")
    return options


def _output_options() -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("-o", "--output", type=Path, help="result file; the format follows .json/.csv/.txt")
    options.add_argument("-f", "--format", type=OutputFormat, choices=list(OutputFormat), help="result format")
    options.add_argument("--columns", type=_column_list, help="columns of the text table, comma separated")
    options.add_argument("--rows", type=_row_count, default=DEFAULT_SUMMARY_ROWS, help="most rows of the text table")
    options.add_argument("-q", "--quiet", action="store_true", help="no text table when writing a file")
    return options


def _column_list(text: str) -> list[str]:
    return [column.strip() for column in text.split(",") if column.strip()]


def _positive_int(text: str) -> int:
    value = _integer(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"{text!r}: must be at least 1")
    return value


def _row_count(text: str) -> int:
    value = _integer(text)
    if value < MIN_SUMMARY_ROWS:
        raise argparse.ArgumentTypeError(f"{text!r}: must be at least {MIN_SUMMARY_ROWS}")
    return value


def _integer(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from None
