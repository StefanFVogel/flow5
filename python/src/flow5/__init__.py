"""Python bindings for the flow5 core; all objects live in one process-wide database."""

import atexit
import logging

from flow5._core import (
    Foil,
    Plane,
    PlaneOpp,
    PlanePolar,
    Polar,
    foil_names,
    plane_names,
    reset,
    run_plane,
    run_xfoil,
)

__all__ = [
    "Foil",
    "Plane",
    "PlaneOpp",
    "PlanePolar",
    "Polar",
    "foil_names",
    "plane_names",
    "reset",
    "run_plane",
    "run_xfoil",
]

logger = logging.getLogger(__name__)


def release_core_objects() -> None:
    """Free all core objects at interpreter exit; skipped while an analysis thread still uses them."""
    try:
        reset()
    except RuntimeError as error:
        logger.warning("flow5 objects not released at exit: %s", error)


atexit.register(release_core_objects)
