"""Tool logic for core objects: foils, planes and polars from case descriptions or files, described compactly."""

import dataclasses
import warnings
from collections.abc import Mapping, Sequence

import flow5
from flow5 import Foil, Plane, PlanePolar
from flow5.case import (
    ControlPolarCase,
    FoilCase,
    MixCase,
    PlaneCase,
    PolarCase,
    StabilityPolarCase,
    XmlPolarCase,
    build_foil,
    build_plane_case,
    create_polar_case,
)
from flow5.mcp_server.session import Flow5Session, PolarDescription
from flow5.mcp_server.workspace import Workspace
from flow5.serialize import json_number

PROJECT_SUFFIX = ".fl5"
XML_SUFFIX = ".xml"
FLAPS_SUFFIX = "flaps"
EXPECTED_LOAD_ERRORS = (ValueError, RuntimeError, OSError)


class ObjectService:
    """Creates and loads core objects for the tools and registers them in the session.

    Expects the caller to hold ``session.lock``. Files (``.dat``, plane and polar XML, ``.fl5``) are
    only read inside the workspace and only through the existing readers of the core (no XML
    extension, decision in #1).
    """

    def __init__(self, session: Flow5Session, workspace: Workspace) -> None:
        self._session = session
        self._workspace = workspace

    def create_foil(self, case: FoilCase) -> dict[str, object]:
        """Create a foil from its case (NACA or .dat in the workspace)."""
        if case.dat is not None:
            case = dataclasses.replace(case, dat=str(self._workspace.existing_file(case.dat)))
        return foil_summary(self._session.add_foil(build_foil(case)))

    def build_plane(self, case: PlaneCase) -> dict[str, object]:
        """Create a plane from wings or from a plane XML in the workspace; its foils must exist."""
        if case.xml is not None:
            case = dataclasses.replace(case, xml=str(self._workspace.existing_file(case.xml)))
        return plane_summary(self._session.add_plane(build_plane_case(case)))

    def create_polar(self, plane: str, case: PolarCase, mixes: Sequence[MixCase]) -> dict[str, object]:
        """Create a plane polar from its case; core warnings (e.g. viscous drag with flaps) are returned."""
        target = self._session.plane(plane)
        if isinstance(case, XmlPolarCase):
            case = dataclasses.replace(case, xml=str(self._workspace.existing_file(case.xml)))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            polar = create_polar_case(target, case, mixes)
        polar_id = self._session.add_polar(polar, PolarDescription(case, tuple(mixes)))
        return {"polar": polar_id, "type": polar.type, "warnings": [str(w.message) for w in caught]}

    def set_flaps(self, polar_id: str, flaps: Mapping[str, float]) -> dict[str, object]:
        """A new polar like ``polar_id`` with other flap angles (or T7 flap gains); polars freeze after a run."""
        description = self._session.polar_description(polar_id)
        plane = self._session.plane(self._session.polar(polar_id).plane_name)
        name = self._session.unique_polar_name(plane, f"{description.case.name} {FLAPS_SUFFIX}")
        variant = _with_flaps(description.case, dict(flaps), name)
        return self.create_polar(plane.name, variant, description.mixes)

    def load_file(self, path: str, plane: str | None) -> dict[str, object]:
        """Load a ``.fl5`` project, a plane XML, or (with ``plane``) a plane polar XML."""
        file = self._workspace.existing_file(path)
        if file.suffix == PROJECT_SUFFIX:
            if plane is not None:
                raise ValueError("'plane' is only used for plane polar XML files, not for .fl5 projects")
            return self._load_project(str(file))
        if file.suffix != XML_SUFFIX:
            raise ValueError(f"unsupported file type {file.suffix!r}: use .fl5 (project) or .xml (plane, plane polar)")
        if plane is None:
            return {"loaded": "plane", "plane": plane_summary(self._session.add_plane(Plane.from_xml(str(file))))}
        polar = PlanePolar.from_xml(str(file), self._session.plane(plane))
        return {"loaded": "polar", "polar": self._session.add_polar(polar), "type": polar.type}

    def session_overview(self) -> dict[str, object]:
        """IDs of all objects and results, and a summary of each plane."""
        overview = self._session.overview()
        return {**overview, "plane_details": [plane_summary(p) for p in self._session.planes.values()]}

    def reset(self) -> dict[str, object]:
        """Delete all core objects; results stay readable."""
        self._session.reset()
        return self._session.overview()

    def _load_project(self, file: str) -> dict[str, object]:
        try:
            contents = flow5.load_project(file)
        except EXPECTED_LOAD_ERRORS:
            self._session.forget_handles()
            raise
        self._session.replace_core_objects(contents)
        return {"loaded": "project", "note": "the project replaced all core objects", **self._session.overview()}


def _with_flaps(case: PolarCase, flaps: dict[str, float], name: str) -> PolarCase:
    if isinstance(case, StabilityPolarCase):
        return dataclasses.replace(case, name=name, flap_gains=flaps)
    if isinstance(case, XmlPolarCase | ControlPolarCase):
        raise ValueError(f"set_flaps cannot change a {case.type!r} polar; create a new one with create_polar")
    return dataclasses.replace(case, name=name, flaps=flaps)


def foil_summary(foil: Foil) -> dict[str, object]:
    """Name and hinges of a foil (fractions of chord and thickness)."""
    return {"name": foil.name, "te_hinge": foil.te_hinge, "le_hinge": foil.le_hinge}


def plane_summary(plane: Plane) -> dict[str, object]:
    """Main dimensions, mass and flaps of a plane (SI)."""
    return {
        "name": plane.name,
        "wings": plane.wing_names,
        "span_m": json_number(plane.projected_span),
        "area_m2": json_number(plane.projected_area),
        "mac_m": json_number(plane.mac),
        "mass_kg": json_number(plane.total_mass),
        "cog_m": [json_number(c) for c in plane.cog],
        "flaps": [{"name": flap.name, "side": flap.side} for flap in plane.flaps],
        "thick_surfaces": plane.thick_surfaces,
    }
