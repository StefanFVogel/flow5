"""Python bindings for the flow5 core; all objects live in one process-wide database."""

import atexit
import logging

from flow5._core import (
    Flap,
    Foil,
    Plane,
    PlaneOpp,
    PlanePolar,
    Polar,
    ProjectContents,
    StabilityResult,
    foil_names,
    load_project,
    plane_names,
    reset,
    run_plane,
    run_xfoil,
    save_project,
)
from flow5.analysis import (
    AnalysisMethod,
    ControlPolar,
    FixedAlphaPolar,
    FixedLiftPolar,
    FixedSpeedPolar,
    GlidePolar,
    Inertia,
    MissingPointsWarning,
    Mix,
    OperatingPointsPolar,
    PlaneResults,
    ReferenceDimensions,
    SideslipPolar,
    StabilityPolar,
    ViscousDrag,
    create_polar,
    run,
    run_points,
)
from flow5.flap_sweep import FlapSweep, FlapSweepFailure, FlapSweepStep, sweep_flaps
from flow5.flight_state import (
    Alpha,
    FlightState,
    Lift,
    TimeResponse,
    TrimSolver,
    Velocity,
    trimmed_state,
    trim,
)
from flow5.foil_polars import (
    FoilControlPolar,
    FoilFixedAlphaPolar,
    FoilFixedLiftPolar,
    FoilFixedSpeedPolar,
    FoilResults,
    FoilRubberChordPolar,
    create_foil_polar,
    run_foil,
)
from flow5.geometry import Frame, FuseSpec, PanelDistribution, PointMass, Section, WingSpec, WingType, build_plane

__all__ = [
    "Alpha",
    "AnalysisMethod",
    "ControlPolar",
    "FixedAlphaPolar",
    "FixedLiftPolar",
    "FixedSpeedPolar",
    "Flap",
    "FlapSweep",
    "FlapSweepFailure",
    "FlapSweepStep",
    "FlightState",
    "Foil",
    "FoilControlPolar",
    "FoilFixedAlphaPolar",
    "FoilFixedLiftPolar",
    "FoilFixedSpeedPolar",
    "FoilResults",
    "FoilRubberChordPolar",
    "Frame",
    "FuseSpec",
    "GlidePolar",
    "Inertia",
    "Lift",
    "MissingPointsWarning",
    "Mix",
    "OperatingPointsPolar",
    "PanelDistribution",
    "Plane",
    "PlaneOpp",
    "PlanePolar",
    "PlaneResults",
    "PointMass",
    "Polar",
    "ProjectContents",
    "ReferenceDimensions",
    "Section",
    "SideslipPolar",
    "StabilityPolar",
    "StabilityResult",
    "TimeResponse",
    "TrimSolver",
    "Velocity",
    "ViscousDrag",
    "WingSpec",
    "WingType",
    "build_plane",
    "create_foil_polar",
    "create_polar",
    "foil_names",
    "load_project",
    "plane_names",
    "reset",
    "run",
    "run_foil",
    "run_plane",
    "run_points",
    "run_xfoil",
    "save_project",
    "sweep_flaps",
    "trim",
    "trimmed_state",
]

logger = logging.getLogger(__name__)


def release_core_objects() -> None:
    """Free all core objects at interpreter exit; skipped while an analysis thread still uses them."""
    try:
        reset()
    except RuntimeError as error:
        logger.warning("flow5 objects not released at exit: %s", error)


atexit.register(release_core_objects)
