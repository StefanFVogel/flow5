"""Command-line interface ``flow5`` on top of the Python API (case files, projects, JSON/CSV results)."""

from flow5.cli.app import build_parser, main, run_command
from flow5.cli.exit_code import ExitCode

__all__ = ["ExitCode", "build_parser", "main", "run_command"]
