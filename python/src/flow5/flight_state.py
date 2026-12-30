"""Flight states from type 7 polars: trim inverse (control for a target state) and time responses."""

import math
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from flow5._core import MAX_TIME_STEPS, Plane, PlaneOpp, PlanePolar, StabilityResult
from flow5._core import forced_response as _forced_response
from flow5._core import initial_condition_response as _initial_condition_response
from flow5._core import modal_response as _modal_response
from flow5._core import mode_position as _mode_position
from flow5.analysis import MissingPointsWarning, run

STABILITY_POLAR_TYPE = 7
DEFAULT_CONTROL_TOLERANCE = 1.0e-3
DEFAULT_MAX_ITERATIONS = 60
LONGITUDINAL_STATES = ("u", "w", "q", "theta")
LATERAL_STATES = ("v", "p", "r", "phi")
LONGITUDINAL_MODES = range(4)

ControlHistory = Sequence[tuple[float, float]]


@dataclass(frozen=True)
class Velocity:
    """Trim target: trimmed velocity [m/s]."""

    value: float

    def of(self, opp: PlaneOpp) -> float:
        """Value of the target quantity at a trimmed point."""
        return opp.velocity


@dataclass(frozen=True)
class Lift:
    """Trim target: trimmed lift coefficient CL."""

    value: float

    def of(self, opp: PlaneOpp) -> float:
        """Value of the target quantity at a trimmed point."""
        return opp.cl


@dataclass(frozen=True)
class Alpha:
    """Trim target: trimmed angle of attack [deg]."""

    value: float

    def of(self, opp: PlaneOpp) -> float:
        """Value of the target quantity at a trimmed point."""
        return opp.alpha


TrimTarget = Velocity | Lift | Alpha


@dataclass(frozen=True)
class TimeResponse:
    """Time history of the perturbation state (SI, rad): (u, w, q, theta) or (v, p, r, phi)."""

    time: NDArray[np.float64]
    states: NDArray[np.float64]
    longitudinal: bool

    def __getitem__(self, state: str) -> NDArray[np.float64]:
        """One state by name, e.g. ``response["q"]`` [rad/s]."""
        names = LONGITUDINAL_STATES if self.longitudinal else LATERAL_STATES
        if state not in names:
            raise KeyError(f"{state!r}: states are {', '.join(names)}")
        return self.states[:, names.index(state)]


@dataclass(frozen=True)
class FlightState:
    """A trimmed flight condition of a type 7 polar (Cm = 0, lift = weight).

    ``control`` is the polar's control variable; each flap is deflected by its gain x control
    (``flaps``, deg, + = trailing edge down). Time responses are perturbations about this state.
    ``target_error`` is the target quantity minus the target value for states found by ``trim``
    (None otherwise).
    """

    control: float
    flaps: Mapping[str, float]
    point: PlaneOpp
    target_error: float | None = None

    @property
    def alpha(self) -> float:
        """Trimmed angle of attack [deg]."""
        return self.point.alpha

    @property
    def velocity(self) -> float:
        """Trimmed speed [m/s]."""
        return self.point.velocity

    @property
    def cl(self) -> float:
        """Lift coefficient of the trimmed state."""
        return self.point.cl

    @property
    def stability(self) -> StabilityResult:
        """Stability and control derivatives, state matrices and modes of the trimmed state.

        Raises:
            ValueError: If the point carries no stability results.
        """
        stability = self.point.stability
        if stability is None:
            raise ValueError("the point has no stability results (not a type 7 point)")
        return stability

    def forced_response(
        self,
        controls: Mapping[str, ControlHistory],
        duration: float,
        dt: float,
        longitudinal: bool = True,
    ) -> TimeResponse:
        """Response to the input histories of one or more AVL controls (mixes of the polar).

        The core integrates one control per run (RK4); several controls are superposed, which is exact for
        this linear system up to rounding.

        Args:
            controls: Control name -> at least two (t [s], value) points, linearly interpolated, 0 before
                the first and from the last point on (hold a value by repeating it at the end time).
            duration: End time [s].
            dt: Time step [s].
            longitudinal: Longitudinal (u, w, q, theta) or lateral (v, p, r, phi) states.

        Returns:
            Samples at t = 0, dt, ..., duration; shorter if a state exceeds 1e10 (divergence).

        Raises:
            ValueError: If a control is not a mix of the polar, a history is invalid or the time settings are.
        """
        if not controls:
            raise ValueError("give at least one control history")
        steps = _steps(duration, dt)
        names = list(self.stability.control_names)
        responses = [
            self._single_forced(names, name, history, dt, steps, longitudinal) for name, history in controls.items()
        ]
        length = min(len(time) for time, _ in responses)
        states = np.sum([states[:length] for _, states in responses], axis=0)
        return TimeResponse(responses[0][0][:length], states, longitudinal)

    def _single_forced(
        self, names: list[str], name: str, history: ControlHistory, dt: float, steps: int, longitudinal: bool
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        if name not in names:
            raise ValueError(f"unknown control {name!r}; controls of the polar: {', '.join(names) or 'none'}")
        times = [float(t) for t, _ in history]
        values = [float(v) for _, v in history]
        return _forced_response(self.stability, names.index(name), times, values, dt, steps, longitudinal)

    def initial_response(
        self, initial_state: tuple[float, float, float, float], duration: float, dt: float, longitudinal: bool = True
    ) -> TimeResponse:
        """Free response to an initial perturbation, analytical from the eigen solution.

        Args:
            initial_state: (u, w, q, theta) or (v, p, r, phi) at t = 0 in SI units and rad.
            duration: End time [s].
            dt: Time step [s].
            longitudinal: Which of the two state sets ``initial_state`` is.

        Returns:
            Samples at t = 0, dt, ..., duration; shorter if a modal coefficient exceeds 1e10.
        """
        time, states = _initial_condition_response(
            self.stability, longitudinal, initial_state, dt, _steps(duration, dt) + 1
        )
        return TimeResponse(time, states, longitudinal)

    def modal_response(self, mode: int, duration: float, dt: float) -> TimeResponse:
        """Free response starting from the eigenvector of a mode (its real part at t = 0).

        Args:
            mode: 0-3 longitudinal, 4-7 lateral, in the order of ``stability.eigenvalues``.
            duration: End time [s].
            dt: Time step [s].

        Returns:
            Samples at t = 0, dt, ..., duration; shorter if the mode diverges beyond 1e10.
        """
        time, states = _modal_response(self.stability, mode, dt, _steps(duration, dt) + 1)
        return TimeResponse(time, states, mode in LONGITUDINAL_MODES)

    def mode_position(self, mode: int, t: float) -> tuple[float, ...]:
        """Displacement of the plane in the free oscillation of a mode, as animated in the GUI.

        Args:
            mode: 0-3 longitudinal, 4-7 lateral.
            t: Time [s].

        Returns:
            (x, y, z [m], rx, ry, rz [rad]), the time integrals of the modal state.
        """
        return tuple(_mode_position(self.stability, mode, t))


def _steps(duration: float, dt: float) -> int:
    if not (math.isfinite(duration) and math.isfinite(dt) and duration > 0.0 and dt > 0.0):
        raise ValueError("duration and dt must be finite and > 0 [s]")
    ratio = duration / dt
    if ratio >= MAX_TIME_STEPS:
        raise ValueError(f"duration / dt must be below {MAX_TIME_STEPS} steps")
    return max(1, round(ratio))


def _check_solve_inputs(
    target: TrimTarget, bracket: tuple[float, float], tolerance: float, max_iterations: int
) -> None:
    a, b = bracket
    if not all(math.isfinite(value) for value in (target.value, a, b, tolerance)):
        raise ValueError("target value, bracket and tolerance must be finite")
    if tolerance <= 0.0 or max_iterations < 1:
        raise ValueError("tolerance must be > 0 and max_iterations >= 1")
    if a == b:
        raise ValueError("the bracket needs two different control values")


class TrimSolver:
    """Finds the control value of a type 7 polar whose trimmed point reaches a target quantity.

    The core trims for a given control (alpha for Cm = 0, velocity for lift = weight); this class
    inverts that relation by bracketing root finding (Illinois variant of regula falsi), each
    evaluation being one core run at a single control value. Like any run, each evaluation adds its
    point to the polar.

    Args:
        plane: The plane of the polar.
        polar: A type 7 polar.
        max_threads: Threads of each core run.

    Raises:
        ValueError: If the polar is not of type 7.
    """

    def __init__(self, plane: Plane, polar: PlanePolar, max_threads: int = 1) -> None:
        if polar.type != STABILITY_POLAR_TYPE:
            raise ValueError(f"trim needs a type 7 (stability) polar, '{polar.name}' is type {polar.type}")
        self._plane, self._polar, self._max_threads = plane, polar, max_threads

    def solve(
        self,
        target: TrimTarget,
        bracket: tuple[float, float],
        tolerance: float = DEFAULT_CONTROL_TOLERANCE,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
    ) -> FlightState:
        """Trimmed state at the control value in ``bracket`` where ``target`` is reached.

        Args:
            target: Speed, lift coefficient or angle of attack to reach.
            bracket: Control interval whose ends give target values on both sides.
            tolerance: Accepted interval width in the control.
            max_iterations: Core runs after the two bracket ends.

        Returns:
            The trimmed state at the last evaluated control.

        Raises:
            ValueError: If the inputs are not finite (tolerance > 0, max_iterations >= 1, distinct bracket
                ends), the core finds no trim at an evaluated control, the target is not inside the
                bracket, or the iteration does not converge.
        """
        _check_solve_inputs(target, bracket, tolerance, max_iterations)
        a, b = bracket
        point_a, point_b = self._point(a), self._point(b)
        fa, fb = target.of(point_a) - target.value, target.of(point_b) - target.value
        if fa * fb > 0.0:
            raise ValueError(
                f"target {target} is not reached between control {a} ({target.of(point_a):.6g}) "
                f"and {b} ({target.of(point_b):.6g})"
            )
        for _ in range(max_iterations):
            if fb == 0.0 or abs(b - a) < tolerance:
                return self._state(b, point_b, fb)
            c = b - fb * (b - a) / (fb - fa)
            point_c = self._point(c)
            fc = target.of(point_c) - target.value
            if fc * fb < 0.0:
                a, fa = b, fb
            else:
                fa *= 0.5
            b, fb, point_b = c, fc, point_c
        raise ValueError(f"trim did not converge in {max_iterations} iterations")

    def state_at(self, control: float) -> FlightState:
        """Trimmed state at a given control value.

        Raises:
            ValueError: If the core finds no trimmed state at ``control``.
        """
        return self._state(control, self._point(control))

    def _point(self, control: float) -> PlaneOpp:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", MissingPointsWarning)
            points = run(self._plane, self._polar, [control], self._max_threads).points
        if not points:
            raise ValueError(f"the core found no trimmed state with positive lift at control {control:.6g}")
        return points[0]

    def _state(self, control: float, point: PlaneOpp, target_error: float | None = None) -> FlightState:
        wings = self._polar.flap_wing_count
        gains = {wing: self._polar.flap_angles(wing) for wing in range(wings)}
        flaps = {flap.name: gains[flap.wing][flap.index] * control if flap.wing < wings else 0.0
                 for flap in self._plane.flaps}
        return FlightState(control=control, flaps=flaps, point=point, target_error=target_error)


def trim(
    plane: Plane,
    polar: PlanePolar,
    target: TrimTarget,
    bracket: tuple[float, float],
    tolerance: float = DEFAULT_CONTROL_TOLERANCE,
    max_threads: int = 1,
) -> FlightState:
    """Control value (and flap deflections) of a type 7 polar for a target trimmed state.

    Example: ``trim(plane, t7, Velocity(9.0), bracket=(-6.0, 0.0))`` finds the elevon setting for a
    trimmed flight at 9 m/s. Each evaluation is a core run and adds its point to the polar.

    Args:
        plane: The plane of the polar.
        polar: A type 7 polar.
        target: Speed, lift coefficient or angle of attack to reach.
        bracket: Control interval whose ends give target values on both sides.
        tolerance: Accepted interval width in the control.
        max_threads: Threads of each core run.

    Returns:
        A core trimmed point within ``tolerance`` of the target's control value.

    Raises:
        ValueError: If the polar is not of type 7, the target is outside the bracket, or a run finds no trim.
    """
    return TrimSolver(plane, polar, max_threads).solve(target, bracket, tolerance)


def trimmed_state(plane: Plane, polar: PlanePolar, control: float, max_threads: int = 1) -> FlightState:
    """Trimmed state of a type 7 polar at a given control value (no inversion).

    Args:
        plane: The plane of the polar.
        polar: A type 7 polar.
        control: Control value; each flap is deflected by its gain x control.
        max_threads: Threads of the core run.

    Returns:
        The core trimmed point with its flap deflections.

    Raises:
        ValueError: If the polar is not of type 7 or the core finds no trimmed state.
    """
    return TrimSolver(plane, polar, max_threads).state_at(control)
