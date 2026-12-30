"""Tool logic for core objects: loading planes, polars and projects, and describing them compactly."""

import flow5
from flow5 import Plane, PlanePolar
from flow5.mcp_server.result_tables import rounded
from flow5.mcp_server.session import Flow5Session
from flow5.mcp_server.workspace import Workspace

PROJECT_SUFFIX = ".fl5"
XML_SUFFIX = ".xml"
EXPECTED_LOAD_ERRORS = (ValueError, RuntimeError, OSError)


class ObjectService:
    """Creates and loads core objects for the tools and registers them in the session.

    Expects the caller to hold ``session.lock``. Files are only read inside the workspace and only
    through the existing readers of the core (no XML extension, decision in #1).
    """

    def __init__(self, session: Flow5Session, workspace: Workspace) -> None:
        self._session = session
        self._workspace = workspace

    def load_file(self, path: str, plane: str | None) -> dict[str, object]:
        """Load a ``.fl5`` project, a plane XML, or (with ``plane``) a plane polar XML."""
        file = self._workspace.existing_file(path)
        if file.suffix == PROJECT_SUFFIX:
            if plane is not None:
                raise ValueError("'plane' is only used for plane polar XML files, not for .fl5 projects")
            try:
                contents = flow5.load_project(str(file))
            except EXPECTED_LOAD_ERRORS:
                self._session.forget_handles()
                raise
            self._session.replace_core_objects(contents)
            return {"loaded": "project", "note": "the project replaced all core objects", **self._session.overview()}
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


def plane_summary(plane: Plane) -> dict[str, object]:
    """Main dimensions, mass and flaps of a plane (SI)."""
    return {
        "name": plane.name,
        "wings": plane.wing_names,
        "span_m": rounded(plane.projected_span),
        "area_m2": rounded(plane.projected_area),
        "mac_m": rounded(plane.mac),
        "mass_kg": rounded(plane.total_mass),
        "cog_m": [rounded(c) for c in plane.cog],
        "flaps": [{"name": flap.name, "side": flap.side} for flap in plane.flaps],
        "thick_surfaces": plane.thick_surfaces,
    }
