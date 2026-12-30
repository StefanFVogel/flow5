"""Flap sweeps: one fixed-flap plane polar per deflection, run over the same values of its running variable."""

import dataclasses
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from flow5._core import Plane
from flow5.analysis import (
    DEFAULT_MAX_THREADS,
    FixedAlphaPolar,
    FixedLiftPolar,
    FixedSpeedPolar,
    FlapKey,
    Mix,
    PlaneResults,
    SideslipPolar,
    create_polar,
    run,
)

SweepPolar = FixedSpeedPolar | FixedLiftPolar | FixedAlphaPolar | SideslipPolar
SweepProgress = Callable[[int, int], bool]
NAME_DIGITS = 12


@dataclass(frozen=True)
class FlapSweepStep:
    """Results of one deflection [deg]; ``missing`` counts the points that failed in the core."""

    deflection: float
    polar_name: str
    results: PlaneResults
    missing: int


@dataclass(frozen=True)
class FlapSweepFailure:
    """A deflection [deg] whose polar could not be created or run, with the error message."""

    deflection: float
    error: str


@dataclass(frozen=True)
class FlapSweep:
    """Results of a flap sweep in the order of the deflections that were run.

    ``failed`` lists deflections after the first whose step raised an error. ``cancelled`` is True
    when the progress callback stopped the sweep; the deflections not run are in ``skipped``.
    """

    steps: tuple[FlapSweepStep, ...]
    failed: tuple[FlapSweepFailure, ...] = ()
    skipped: tuple[float, ...] = ()
    cancelled: bool = False

    @property
    def deflections(self) -> tuple[float, ...]:
        """Deflections [deg] that were run."""
        return tuple(step.deflection for step in self.steps)

    @property
    def missing(self) -> int:
        """Number of points that failed in the core over all deflections."""
        return sum(step.missing for step in self.steps)


def sweep_flaps(
    plane: Plane,
    spec: SweepPolar,
    deflections: Sequence[float],
    values: Sequence[float],
    gains: Mix | Mapping[str, float] | Mapping[FlapKey, float],
    name_prefix: str = "flap sweep",
    max_threads: int = DEFAULT_MAX_THREADS,
    on_step: SweepProgress | None = None,
) -> FlapSweep:
    """Run one polar per deflection: each flap is set to its ``spec.flaps`` value + gain x deflection.

    Args:
        plane: Plane with the flaps.
        spec: Fixed-flap polar of types 1, 2, 3 (alpha), 4 (velocity) or 5 (beta), e.g.
            ``FixedSpeedPolar(velocity=15.0)``.
        deflections: Deflections [deg], + = trailing edge down for a gain of +1.
        values: Running variable of the polar type at each deflection, e.g. alpha [deg] for type 1.
        gains: Mix or gain per flap (name or (wing, index)), e.g. ``{"Main wing_flap_1": 1, ...}``.
        name_prefix: Polar names are ``"<prefix> <deflection>"`` and must not exist on the plane; use
            another prefix to sweep the same plane again.
        max_threads: Threads per run.
        on_step: Called after each deflection with (done, total); returning False stops the sweep.

    Returns:
        The sweep with the results per deflection that was run; errors of later deflections are
        collected in ``failed``.

    Raises:
        ValueError: If the inputs are invalid, or the first deflection fails (e.g. unknown flap,
            polar name taken).
    """
    _check_inputs(deflections, values)
    flap_gains = _gain_map(gains)
    steps = [_run_step(plane, spec, float(deflections[0]), flap_gains, values, name_prefix, max_threads)]
    failed: list[FlapSweepFailure] = []
    for i, deflection in enumerate(deflections[1:], start=1):
        if on_step is not None and not on_step(i, len(deflections)):
            return FlapSweep(tuple(steps), tuple(failed), tuple(float(d) for d in deflections[i:]), cancelled=True)
        try:
            steps.append(_run_step(plane, spec, float(deflection), flap_gains, values, name_prefix, max_threads))
        except (ValueError, RuntimeError) as error:
            failed.append(FlapSweepFailure(float(deflection), str(error)))
    if on_step is not None:
        on_step(len(deflections), len(deflections))
    return FlapSweep(tuple(steps), tuple(failed))


def _gain_map(gains: Mix | Mapping[str, float] | Mapping[FlapKey, float]) -> Mapping[FlapKey, float]:
    if isinstance(gains, Mix):
        return gains.gains
    return {flap: gain for flap, gain in gains.items()}


def _check_inputs(deflections: Sequence[float], values: Sequence[float]) -> None:
    if not deflections or not values:
        raise ValueError("a flap sweep needs at least one deflection and one value of the running variable")
    if not all(math.isfinite(v) for v in [*deflections, *values]):
        raise ValueError("deflections and values must be finite")
    if len(set(deflections)) != len(deflections):
        raise ValueError("deflections must be distinct")


def _run_step(
    plane: Plane,
    spec: SweepPolar,
    deflection: float,
    gains: Mapping[FlapKey, float],
    values: Sequence[float],
    name_prefix: str,
    max_threads: int,
) -> FlapSweepStep:
    flaps = dict(spec.flaps)
    for key, gain in gains.items():
        flaps[key] = flaps.get(key, 0.0) + gain * deflection
    name = f"{name_prefix} {deflection:+.{NAME_DIGITS}g}"
    polar = create_polar(plane, dataclasses.replace(spec, flaps=flaps), name)
    results = run(plane, polar, values, max_threads)
    return FlapSweepStep(deflection, name, results, len(values) - len(results.points))
