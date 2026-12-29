"""Flight states (#5): trim inverse over type 7 and time responses (#8), checked against FlyingWingFlaps and numpy."""

import math

import numpy as np
import pytest
from test_analysis import PITCH, ROLL, printed_tolerance
from test_geometry import build_flying_wing
from test_plane_run import MAX_THREADS, make_flying_wing

import flow5
from flow5.flight_state import TrimTarget

# trimmed condition of API_examples/FlyingWingFlaps (C++ log, section "Time response")
REFERENCE_CONTROL = -3.0
REFERENCE_ALPHA = "7.859"
REFERENCE_VELOCITY = "7.898"
REFERENCE_EIGENVALUES = [
    ("-14.41537", "-15.08078"),
    ("-14.41537", "15.08078"),
    ("0.00385", "-1.41702"),
    ("0.00385", "1.41702"),
    ("-17.28837", "0.00000"),
    ("-0.03147", "-1.13031"),
    ("-0.03147", "1.13031"),
    ("-0.00657", "0.00000"),
]
TRIM_BRACKET = (-6.0, 0.0)
ELEVON_PULSE = [(0.0, 0.0), (0.2, 1.0), (0.8, 1.0), (1.0, 0.0)]  # (t [s], control value)
DURATION, DT = 3.0, 0.01  # s
RK4_TOLERANCE = 1e-12
ANALYTIC_TOLERANCE = 1e-9
POSITION_STEP = 1e-5  # s, central difference
POSITION_TOLERANCE = 1e-6


@pytest.fixture
def setup() -> tuple[flow5.Plane, flow5.PlanePolar]:
    make_flying_wing()
    plane = build_flying_wing()
    polar = flow5.create_polar(plane, flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH, ROLL]), "T7")
    return plane, polar


@pytest.fixture
def trimmed(setup: tuple[flow5.Plane, flow5.PlanePolar]) -> flow5.FlightState:
    plane, polar = setup
    return flow5.trimmed_state(plane, polar, REFERENCE_CONTROL, max_threads=MAX_THREADS)


def history_value(history: list[tuple[float, float]], t: float) -> float:
    """Linear interpolation, 0 before the first and from the last point on (stability::ControlHistory)."""
    times, values = zip(*history)
    if t < times[0] or t >= times[-1]:
        return 0.0
    return float(np.interp(t, times, values))


def rk4(a: np.ndarray, inputs: list[tuple[np.ndarray, list[tuple[float, float]]]], steps: int) -> np.ndarray:
    y = np.zeros(4)
    states = [y]
    for i in range(steps):
        t = i * DT

        def f(time: float, state: np.ndarray) -> np.ndarray:
            return a @ state + sum(b * history_value(history, time) for b, history in inputs)

        k1 = f(t, y)
        k2 = f(t + DT / 2, y + DT / 2 * k1)
        k3 = f(t + DT / 2, y + DT / 2 * k2)
        k4 = f(t + DT, y + DT * k3)
        y = y + DT / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        states.append(y)
    return np.array(states)


def test_trimmed_state_matches_cpp(trimmed: flow5.FlightState) -> None:
    assert trimmed.alpha == pytest.approx(float(REFERENCE_ALPHA), abs=printed_tolerance(REFERENCE_ALPHA))
    assert trimmed.velocity == pytest.approx(float(REFERENCE_VELOCITY), abs=printed_tolerance(REFERENCE_VELOCITY))
    assert trimmed.flaps == {"Main wing_flap_1": REFERENCE_CONTROL, "Main wing_flap_2": REFERENCE_CONTROL}
    for value, (real, imag) in zip(trimmed.stability.eigenvalues, REFERENCE_EIGENVALUES, strict=True):
        assert value.real == pytest.approx(float(real), abs=printed_tolerance(real))
        assert value.imag == pytest.approx(float(imag), abs=printed_tolerance(imag))


@pytest.mark.parametrize(
    "target",
    [flow5.Velocity(float(REFERENCE_VELOCITY)), flow5.Alpha(float(REFERENCE_ALPHA)), flow5.Lift(0.4839)],
    ids=["velocity", "alpha", "lift"],
)
def test_trim_inverse_finds_the_reference_control(
    setup: tuple[flow5.Plane, flow5.PlanePolar], target: TrimTarget
) -> None:
    plane, polar = setup
    state = flow5.trim(plane, polar, target, TRIM_BRACKET, max_threads=MAX_THREADS)

    # the targets are printed with 3-4 digits; d(target)/d(control) makes that a few 1e-3 in the control
    assert state.control == pytest.approx(REFERENCE_CONTROL, abs=5e-3)
    assert target.of(state.point) == pytest.approx(target.value, rel=1e-3)
    assert state.target_error == pytest.approx(target.of(state.point) - target.value, abs=1e-12)
    assert state.point.cm == pytest.approx(0.0, abs=1e-6)


def test_trim_reports_unreachable_targets(setup: tuple[flow5.Plane, flow5.PlanePolar]) -> None:
    plane, polar = setup
    with pytest.raises(ValueError, match="not reached"):
        flow5.trim(plane, polar, flow5.Velocity(30.0), TRIM_BRACKET)
    with pytest.raises(ValueError, match="no trimmed state"):
        flow5.trim(plane, polar, flow5.Velocity(8.0), (-3.0, 5.0))  # TE down: no trim with positive lift
    t1 = flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=10.0), "T1")
    with pytest.raises(ValueError, match="type 7"):
        flow5.trim(plane, t1, flow5.Velocity(8.0), TRIM_BRACKET)


@pytest.mark.parametrize(
    ("target", "bracket", "tolerance", "max_iterations", "message"),
    [
        (flow5.Velocity(math.nan), TRIM_BRACKET, 1e-3, 60, "finite"),
        (flow5.Velocity(8.0), (-6.0, math.inf), 1e-3, 60, "finite"),
        (flow5.Velocity(8.0), TRIM_BRACKET, 0.0, 60, "tolerance must be > 0"),
        (flow5.Velocity(8.0), TRIM_BRACKET, 1e-3, 0, "max_iterations >= 1"),
        (flow5.Velocity(8.0), (-3.0, -3.0), 1e-3, 60, "two different"),
    ],
    ids=["nan-target", "inf-bracket", "zero-tolerance", "no-iterations", "empty-bracket"],
)
def test_trim_rejects_invalid_inputs(
    setup: tuple[flow5.Plane, flow5.PlanePolar],
    target: TrimTarget,
    bracket: tuple[float, float],
    tolerance: float,
    max_iterations: int,
    message: str,
) -> None:
    plane, polar = setup
    with pytest.raises(ValueError, match=message):
        flow5.TrimSolver(plane, polar).solve(target, bracket, tolerance, max_iterations)
    assert polar.data()["CL"].size == 0


def test_trimmed_state_has_no_target_error(trimmed: flow5.FlightState) -> None:
    assert trimmed.target_error is None


def test_forced_response_equals_rk4_of_the_state_matrices(trimmed: flow5.FlightState) -> None:
    stability = trimmed.stability
    for longitudinal, a, b in ((True, stability.a_long, stability.b_long), (False, stability.a_lat, stability.b_lat)):
        response = trimmed.forced_response({"pitch": ELEVON_PULSE}, DURATION, DT, longitudinal)
        expected = rk4(np.array(a), [(np.array(b[0]), ELEVON_PULSE)], round(DURATION / DT))
        np.testing.assert_allclose(response.states, expected, atol=RK4_TOLERANCE)
        np.testing.assert_allclose(response.time, DT * np.arange(len(expected)), atol=RK4_TOLERANCE)


def test_elevon_pulse_is_plausible(trimmed: flow5.FlightState) -> None:
    pitch = trimmed.forced_response({"pitch": ELEVON_PULSE}, DURATION, DT)
    roll = trimmed.forced_response({"roll": ELEVON_PULSE}, DURATION, DT, longitudinal=False)
    lde_roll = trimmed.stability.control_derivatives[1]["Lde"]

    assert pitch["q"][1] < 0.0  # trailing edge down pitches the nose down
    assert np.sign(roll["p"][1]) == np.sign(lde_roll)
    assert np.max(np.abs(pitch["theta"])) > 0.0


def test_several_controls_superpose(trimmed: flow5.FlightState) -> None:
    roll_step = [(0.0, 0.0), (0.1, 0.5), (2.0025, 0.5)]
    both = trimmed.forced_response({"pitch": ELEVON_PULSE, "roll": roll_step}, DURATION, DT, longitudinal=False)
    stability = trimmed.stability
    a, b = np.array(stability.a_lat), np.array(stability.b_lat)
    expected = rk4(a, [(b[0], ELEVON_PULSE), (b[1], roll_step)], round(DURATION / DT))

    np.testing.assert_allclose(both.states, expected, atol=RK4_TOLERANCE)


def test_initial_response_equals_the_eigen_solution(trimmed: flow5.FlightState) -> None:
    y0 = (1.0, 0.5, 0.1, 0.0)
    response = trimmed.initial_response(y0, DURATION, DT)
    eigenvalues, vectors = np.linalg.eig(np.array(trimmed.stability.a_long))
    coefficients = np.linalg.solve(vectors, np.array(y0))
    expected = np.real((vectors @ (coefficients[:, None] * np.exp(np.outer(eigenvalues, response.time)))).T)

    np.testing.assert_allclose(response.states, expected, atol=ANALYTIC_TOLERANCE)


@pytest.mark.parametrize("mode", range(8))
def test_modal_response_is_the_mode_solution(trimmed: flow5.FlightState, mode: int) -> None:
    response = trimmed.modal_response(mode, DURATION, DT)
    eigenvalue = trimmed.stability.eigenvalues[mode]
    vector = np.array(trimmed.stability.eigenvectors[mode])
    expected = np.real(np.exp(eigenvalue * response.time)[:, None] * vector)

    assert response.longitudinal == (mode < 4)
    np.testing.assert_allclose(response.time, DT * np.arange(round(DURATION / DT) + 1), atol=RK4_TOLERANCE)
    np.testing.assert_allclose(response.states, expected, atol=ANALYTIC_TOLERANCE)


def mode_state(trimmed: flow5.FlightState, mode: int, t: float) -> np.ndarray:
    eigenvalue = trimmed.stability.eigenvalues[mode]
    return np.real(np.array(trimmed.stability.eigenvectors[mode]) * np.exp(eigenvalue * t))


def position_rate(trimmed: flow5.FlightState, mode: int, t: float) -> np.ndarray:
    before, after = (np.array(trimmed.mode_position(mode, t + h)) for h in (-POSITION_STEP, POSITION_STEP))
    return (after - before) / (2 * POSITION_STEP)


@pytest.mark.parametrize("mode", [0, 2])
def test_longitudinal_mode_position_integrates_the_state(trimmed: flow5.FlightState, mode: int) -> None:
    t = 0.3
    u, w, q, theta = mode_state(trimmed, mode, t)
    rate = position_rate(trimmed, mode, t)
    expected = [u, 0.0, w - trimmed.stability.velocity * theta, 0.0, q, 0.0]

    assert trimmed.stability.velocity == trimmed.velocity
    np.testing.assert_allclose(rate, expected, rtol=POSITION_TOLERANCE, atol=POSITION_TOLERANCE)


@pytest.mark.parametrize("mode", [5, 7])
def test_lateral_mode_position_integrates_the_state(trimmed: flow5.FlightState, mode: int) -> None:
    t = 0.3
    v, _, r, phi = mode_state(trimmed, mode, t)
    position = trimmed.mode_position(mode, t)
    rate = position_rate(trimmed, mode, t)

    assert position[3] == pytest.approx(phi, abs=ANALYTIC_TOLERANCE)
    assert rate[5] == pytest.approx(r, rel=POSITION_TOLERANCE, abs=POSITION_TOLERANCE)
    expected_y_rate = v + trimmed.stability.velocity * position[5]
    assert rate[1] == pytest.approx(expected_y_rate, rel=POSITION_TOLERANCE, abs=POSITION_TOLERANCE)


def test_mode_index_is_checked(trimmed: flow5.FlightState) -> None:
    with pytest.raises(ValueError, match="mode must be"):
        trimmed.modal_response(8, DURATION, DT)
    with pytest.raises(ValueError, match="mode must be"):
        trimmed.mode_position(-1, 0.0)


def test_time_response_input_errors(trimmed: flow5.FlightState) -> None:
    with pytest.raises(ValueError, match="unknown control 'yaw'"):
        trimmed.forced_response({"yaw": ELEVON_PULSE}, DURATION, DT)
    with pytest.raises(ValueError, match="increasing"):
        trimmed.forced_response({"pitch": [(0.0, 0.0), (0.0, 1.0)]}, DURATION, DT)
    with pytest.raises(ValueError, match="at least two"):
        trimmed.forced_response({"pitch": [(0.0, 1.0)]}, DURATION, DT)
    with pytest.raises(ValueError, match="steps"):
        trimmed.forced_response({"pitch": ELEVON_PULSE}, 1e308, 1e-300)
    with pytest.raises(ValueError, match="dt"):
        trimmed.forced_response({"pitch": ELEVON_PULSE}, DURATION, 0.0)
    with pytest.raises(KeyError, match="states are"):
        _ = trimmed.initial_response((0.0, 0.0, 0.0, 0.0), DURATION, DT)["p"]
