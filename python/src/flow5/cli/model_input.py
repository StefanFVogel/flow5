"""Inputs of the CLI commands: a case file (JSON/YAML) or a flow5 project (.fl5), built in the core."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from flow5._core import Foil, Plane, PlanePolar, load_project
from flow5.case import YAML_SUFFIXES, Case, MixCase, PolarCase, XmlPolarCase, build_case, load_case
from flow5.case_export import CaseExporter, project_plane
from flow5.cli.exit_code import UsageError

PROJECT_SUFFIX = ".fl5"
DAT_SUFFIX = ".dat"
CASE_SUFFIXES = (".json", *YAML_SUFFIXES)


@dataclass(frozen=True)
class PlaneModel:
    """A built plane with its polars, their case descriptions and the flap mixes."""

    plane: Plane
    polars: Mapping[str, PlanePolar]
    polar_cases: Mapping[str, PolarCase]
    mixes: tuple[MixCase, ...]

    def select_polar(self, name: str | None, types: Collection[int], purpose: str) -> PlanePolar:
        """The polar of that name, or the only polar of one of ``types``.

        Raises:
            UsageError: If there is no such polar, it has another type, or several polars fit.
        """
        if name is not None:
            return self._named_polar(name, types, purpose)
        fitting = {n: polar for n, polar in self.polars.items() if polar.type in types}
        if len(fitting) != 1:
            raise UsageError(
                f"--polar: choose a polar of type {_types(types)} for {purpose}; fitting: {_names(fitting)}"
            )
        return next(iter(fitting.values()))

    def _named_polar(self, name: str, types: Collection[int], purpose: str) -> PlanePolar:
        polar = self.polars.get(name)
        if polar is None:
            raise UsageError(f"--polar: no polar {name!r}; polars: {_names(self.polars)}")
        if polar.type not in types:
            raise UsageError(f"--polar: {purpose} needs a polar of type {_types(types)}, {name!r} is T{polar.type}")
        return polar

    def find_mix(self, name: str) -> MixCase:
        """Mix by name.

        Raises:
            UsageError: If there is no such mix.
        """
        for mix in self.mixes:
            if mix.name == name:
                return mix
        raise UsageError(f"--mix: no mix {name!r}; mixes: {', '.join(m.name for m in self.mixes) or 'none'}")


class ModelLoader:
    """Reads case files and projects into the core (which is reset by projects)."""

    def __init__(self, thick_surfaces: bool = False) -> None:
        self._thick_surfaces = thick_surfaces

    def plane_model(self, path: Path, plane_name: str | None = None, describe: bool = False) -> PlaneModel:
        """Plane, polars and mixes of a case file or a project.

        Args:
            path: Case file (.json/.yaml/.yml) or project (.fl5).
            plane_name: Plane of a project with several planes.
            describe: Also describe project and XML polars as cases (and their T7 controls as mixes);
                needed for flap sweeps only.

        Raises:
            FileNotFoundError: If the file does not exist.
            CaseError: If the case is invalid or a project plane cannot be chosen or described.
            UsageError: If the file type is unknown, or the case has no plane or another one than ``plane_name``.
        """
        check_input_file(path)
        if path.suffix.lower() == PROJECT_SUFFIX:
            return self._project_model(path, plane_name, describe)
        return _case_model(load_case(check_case_file(path)), plane_name, describe)

    def foils(self, path: Path) -> dict[str, Foil]:
        """Foils of a case file or project, or the foil of a .dat file.

        Raises:
            FileNotFoundError: If the file does not exist.
            CaseError: If a case foil is invalid.
            UsageError: If the file type is unknown.
        """
        check_input_file(path)
        suffix = path.suffix.lower()
        if suffix == DAT_SUFFIX:
            foil = Foil.from_dat(str(path))
            return {foil.name: foil}
        if suffix == PROJECT_SUFFIX:
            return {foil.name: foil for foil in load_project(str(path), self._thick_surfaces).foils}
        return build_case(replace(load_case(check_case_file(path)), plane=None, mixes=(), polars=())).foils

    def _project_model(self, path: Path, plane_name: str | None, describe: bool) -> PlaneModel:
        plane, polars = project_plane(load_project(str(path), self._thick_surfaces), plane_name)
        meshed = {polar.name: polar for polar in polars if polar.thin_surfaces != plane.thick_surfaces}
        if not describe:
            return PlaneModel(plane, meshed, {}, ())
        exporter = CaseExporter(plane)
        cases = {name: exporter.polar_case(polar, f"polars[{i}]") for i, (name, polar) in enumerate(meshed.items())}
        return PlaneModel(plane, meshed, cases, exporter.mixes)


def _case_model(case: Case, plane_name: str | None, describe: bool) -> PlaneModel:
    if case.plane is not None and plane_name not in (None, case.plane.name):
        raise UsageError(f"--plane: the case describes plane {case.plane.name!r}")
    objects = build_case(case)
    if objects.plane is None:
        raise UsageError("the case has no plane")
    model = PlaneModel(objects.plane, objects.polars, {polar.name: polar for polar in case.polars}, case.mixes)
    return _with_xml_descriptions(model) if describe else model


def _with_xml_descriptions(model: PlaneModel) -> PlaneModel:
    exporter = CaseExporter(model.plane)
    described = {
        name: exporter.polar_case(model.polars[name], f"polar {name!r}")
        for name, polar in model.polar_cases.items()
        if isinstance(polar, XmlPolarCase)
    }
    mixes = merged_mixes(model.mixes, exporter.mixes)
    return replace(model, polar_cases={**model.polar_cases, **described}, mixes=mixes)


def merged_mixes(kept: Sequence[MixCase], added: Sequence[MixCase]) -> tuple[MixCase, ...]:
    """``kept``, then the mixes of ``added`` whose names are not taken."""
    names = {mix.name for mix in kept}
    return (*kept, *(mix for mix in added if mix.name not in names))


def select_foil(foils: Mapping[str, Foil], name: str | None) -> Foil:
    """The foil of that name, or the only foil.

    Raises:
        UsageError: If there is no such foil or several and no name.
    """
    if name is None and len(foils) == 1:
        return next(iter(foils.values()))
    if name is not None and name in foils:
        return foils[name]
    raise UsageError(f"--foil: choose one of the foils: {_names(foils)}")


def check_case_file(path: Path) -> Path:
    """The path of a case file.

    Raises:
        UsageError: If the suffix is not one of a case file.
    """
    if path.suffix.lower() not in CASE_SUFFIXES:
        raise UsageError(f"{path.name}: give a case file ({', '.join(CASE_SUFFIXES)}) or a project ({PROJECT_SUFFIX})")
    return path


def check_input_file(path: Path) -> None:
    """Raises ``FileNotFoundError`` if ``path`` is not an existing file (exit code 3)."""
    if not path.is_file():
        raise FileNotFoundError(f"{path}: no such file")


def _names(objects: Mapping[str, object]) -> str:
    return ", ".join(objects) or "none"


def _types(types: Collection[int]) -> str:
    return "/".join(f"T{t}" for t in sorted(types))
