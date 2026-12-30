"""The ``flow5`` sub-commands: foil polar, plane analyze / sweep-flaps / trim and convert."""

import argparse
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TextIO

from flow5._core import save_project
from flow5.analysis import run
from flow5.case import Case, build_case, load_case, save_case, sweep_spec
from flow5.case_export import case_from_plane, case_from_project, relative_paths
from flow5.cli.exit_code import ExitCode, NoTrimError, OutputError, UsageError
from flow5.cli.model_input import (
    CASE_SUFFIXES,
    PROJECT_SUFFIX,
    ModelLoader,
    PlaneModel,
    check_case_file,
    check_input_file,
    merged_mixes,
    select_foil,
)
from flow5.cli.result_output import ResultOutput
from flow5.flap_sweep import sweep_flaps
from flow5.flight_state import Alpha, FlightState, Lift, TrimTarget, Velocity, trim, trimmed_state
from flow5.foil_polars import FoilFixedSpeedPolar, create_foil_polar, run_foil
from flow5.serialize import (
    Table,
    flight_state_to_dict,
    json_number,
    results_table,
    results_to_dict,
    sweep_table,
    sweep_to_dict,
    table_rows,
)

ANALYZE_TYPES = (1, 2, 3, 4, 5, 6, 7)
SWEEP_TYPES = (1, 2, 3, 4, 5)
TRIM_TYPES = (7,)
RESULT_VIEW = ("alpha", "beta", "velocity", "ctrl", "cl", "cd", "cm")
SWEEP_VIEW = ("deflection", "alpha", "velocity", "cl", "cd", "cm")
FOIL_VIEW = ("alpha", "cl", "cd", "cm", "xtr_top", "xtr_bot")
FLAP_COLUMN_PREFIX = "flap_"


class Flow5Commands:
    """Runs one sub-command on parsed arguments and writes its result."""

    def __init__(self, stdout: TextIO, stderr: TextIO) -> None:
        self._stdout = stdout
        self._stderr = stderr

    def foil_polar(self, args: argparse.Namespace) -> ExitCode:
        """XFoil type 1 polar (fixed Reynolds number) of a foil over an alpha or CL range."""
        output = self._output(args)
        foil = select_foil(ModelLoader().foils(args.input), args.foil)
        spec = FoilFixedSpeedPolar(
            reynolds=args.reynolds,
            mach=args.mach,
            ncrit=args.ncrit,
            xtr_top=args.xtr_top,
            xtr_bot=args.xtr_bot,
            flap_angle=args.flap_angle,
        )
        polar = create_foil_polar(foil, spec, args.name or f"T1 Re {args.reynolds:g}")
        sequence = args.cl if args.cl is not None else args.alpha
        results = run_foil(polar, [sequence], cl_sequence=args.cl is not None)
        table: Table = {column: [json_number(v) for v in values] for column, values in results.table.items()}
        output.write({"foil": foil.name, "polar": polar.name, "rows": table_rows(table)}, table, FOIL_VIEW)
        return ExitCode.OK

    def plane_analyze(self, args: argparse.Namespace) -> ExitCode:
        """Run a plane polar of types 1-7 over its running variable."""
        output = self._output(args)
        model = _plane_model(args)
        polar = model.select_polar(args.polar, ANALYZE_TYPES, "analyze")
        results = run(model.plane, polar, args.values, args.threads)
        flaps = _flap_names(model)
        output.write(results_to_dict(results, flaps), results_table(results, flaps), RESULT_VIEW)
        return ExitCode.OK

    def plane_sweep_flaps(self, args: argparse.Namespace) -> ExitCode:
        """One polar per flap deflection of a mix or of given flap gains."""
        output = self._output(args)
        model = _plane_model(args, describe=True)
        polar = model.select_polar(args.polar, SWEEP_TYPES, "a flap sweep")
        spec = sweep_spec(model.polar_cases[polar.name], model.mixes, f"polar {polar.name!r}")
        flap_gains = _flap_gains(model, args.mix, args.gain)
        sweep = sweep_flaps(model.plane, spec, args.deflections, args.values, flap_gains, max_threads=args.threads)
        for failure in sweep.failed:
            self._stderr.write(f"deflection {failure.deflection:g} failed: {failure.error}\n")
        flaps = _flap_names(model)
        output.write(sweep_to_dict(sweep, flaps), sweep_table(sweep, flaps), SWEEP_VIEW)
        return ExitCode.MISSING_POINTS if sweep.failed or sweep.missing else ExitCode.OK

    def plane_trim(self, args: argparse.Namespace) -> ExitCode:
        """Trimmed state of a type 7 polar at a control value or for a target speed, CL or alpha."""
        output = self._output(args)
        target = _trim_target(args)
        model = _plane_model(args)
        polar = model.select_polar(args.polar, TRIM_TYPES, "trim")
        try:
            if target is None:
                state = trimmed_state(model.plane, polar, args.control, args.threads)
            else:
                state = trim(model.plane, polar, target, args.bracket, max_threads=args.threads)
        except ValueError as error:
            raise NoTrimError(str(error)) from error
        output.write(flight_state_to_dict(state), _state_table(state))
        return ExitCode.OK

    def convert(self, args: argparse.Namespace) -> ExitCode:
        """Case file to case file or project, project to case file; unknown foils become .dat files."""
        source: Path = args.input
        target: Path = args.output
        check_input_file(source)
        _check_target(source, target, args.overwrite)
        if target.suffix.lower() == PROJECT_SUFFIX:
            build_case(load_case(check_case_file(source)))
            _written(target, lambda: save_project(str(target)))
        else:
            foil_dir: Path = args.foil_dir if args.foil_dir is not None else target.parent
            _written(foil_dir, lambda: foil_dir.mkdir(parents=True, exist_ok=True))
            case = relative_paths(_source_case(source, foil_dir, args), target.parent)
            _written(target, lambda: save_case(case, target))
        self._stdout.write(f"written to {target}\n")
        return ExitCode.OK

    def _output(self, args: argparse.Namespace) -> ResultOutput:
        output: Path | None = args.output
        if output is not None and output.resolve() == Path(args.input).resolve():
            raise UsageError("--output: the result would replace the input file")
        return ResultOutput(self._stdout, output, args.format, args.columns, args.rows, args.quiet)


CommandHandler = Callable[[Flow5Commands, argparse.Namespace], ExitCode]


def _plane_model(args: argparse.Namespace, describe: bool = False) -> PlaneModel:
    return ModelLoader(args.thick_surfaces).plane_model(args.input, args.plane, describe)


def _flap_names(model: PlaneModel) -> list[str]:
    return [flap.name for flap in model.plane.flaps]


def _flap_gains(model: PlaneModel, mix: str | None, pairs: Sequence[tuple[str, float]] | None) -> dict[str, float]:
    if mix is not None:
        return dict(model.find_mix(mix).gains)
    pairs = pairs or ()
    gains = dict(pairs)
    if len(gains) != len(pairs):
        raise UsageError("--gain: each flap may be given once")
    return gains


def _trim_target(args: argparse.Namespace) -> TrimTarget | None:
    targets: list[TrimTarget] = []
    if args.velocity is not None:
        targets.append(Velocity(args.velocity))
    if args.target_cl is not None:
        targets.append(Lift(args.target_cl))
    if args.target_alpha is not None:
        targets.append(Alpha(args.target_alpha))
    if (args.bracket is None) == bool(targets):
        raise UsageError("--bracket: give the control interval low:high with a target, not with --control")
    return targets[0] if targets else None


def _state_table(state: FlightState) -> Table:
    data = flight_state_to_dict(state)
    table: Table = {
        "control": [data["control"]],
        "alpha": [data["alpha"]],
        "velocity": [data["velocity"]],
        "cl": [data["cl"]],
        "cm": [data["cm"]],
        "target_error": [data["target_error"]],
    }
    return table | {f"{FLAP_COLUMN_PREFIX}{name}": [angle] for name, angle in data["flaps"].items()}


def _check_target(source: Path, target: Path, overwrite: bool) -> None:
    suffix = target.suffix.lower()
    if suffix not in (*CASE_SUFFIXES, PROJECT_SUFFIX):
        raise UsageError(f"{target.name}: convert to {', '.join(CASE_SUFFIXES)} or {PROJECT_SUFFIX}")
    if suffix == PROJECT_SUFFIX and source.suffix.lower() == PROJECT_SUFFIX:
        raise UsageError("both files are projects; convert a project to a case file")
    if target.exists() and not overwrite:
        raise UsageError(f"{target} exists; use --overwrite to replace it")


def _written(path: Path, write: Callable[[], object]) -> None:
    try:
        write()
    except OSError as error:
        raise OutputError(f"cannot write {path}: {error}") from error


def _source_case(source: Path, foil_dir: Path, args: argparse.Namespace) -> Case:
    if source.suffix.lower() == PROJECT_SUFFIX:
        return case_from_project(source, foil_dir, args.plane, args.thick_surfaces, args.overwrite)
    case = load_case(check_case_file(source))
    objects = build_case(case)
    if objects.plane is None:
        return case
    polars = [objects.polars[polar.name] for polar in case.polars]
    exported = case_from_plane(objects.plane, polars, foil_dir, case.foils, args.overwrite)
    return replace(exported, mixes=merged_mixes(case.mixes, exported.mixes))
