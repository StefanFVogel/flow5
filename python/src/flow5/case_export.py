"""Case export: an existing plane with its polars and foils (built, from XML or a .fl5 project) as an editable case."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TypedDict

from flow5._core import (
    Foil,
    FrameInput,
    FuseInput,
    Plane,
    PlanePolar,
    PointMassInput,
    PolarInput,
    ProjectContents,
    SectionInput,
    WingInput,
    load_project,
    plane_inputs,
    plane_polar_input,
)
from flow5.analysis import AnalysisMethod, ReferenceDimensions, ViscousDrag
from flow5.case import (
    Case,
    CaseError,
    ControlPolarCase,
    FixedAlphaPolarCase,
    FixedLiftPolarCase,
    FixedSpeedPolarCase,
    FoilCase,
    FrameCase,
    FuseCase,
    GlidePolarCase,
    Hinge,
    InertiaCase,
    MixCase,
    OperatingPointsPolarCase,
    PlaneCase,
    PointMassCase,
    PolarCase,
    SectionCase,
    SideslipPolarCase,
    StabilityPolarCase,
    WingCase,
)
from flow5.geometry import MIN_SECTION_GAP, PanelDistribution, WingType

DAT_SUFFIX = ".dat"
STABILITY_POLAR_TYPE = 7
CONTROL_POLAR_TYPE = 6
FORBIDDEN_FILE_CHARACTERS = frozenset('/\\\0:*?"<>|')  # not allowed in file names on Linux or Windows

Range = tuple[float, float]
Vector3 = tuple[float, float, float]


class PolarOptions(TypedDict):
    """Keyword arguments shared by all polar case classes (``PolarCaseOptions``)."""

    name: str
    method: AnalysisMethod
    viscous_drag: ViscousDrag
    ncrit: float
    xtr_top: float
    xtr_bot: float
    transition_at_hinge: bool
    density: float
    kinematic_viscosity: float
    ground_height: float | None
    reference: ReferenceDimensions
    reference_dimensions: Vector3 | None
    include_other_wing_areas: bool
    inertia: InertiaCase | None


class CaseExporter:
    """Describes one plane, its polars and its foils as a case.

    Foils listed in ``known_foils`` (e.g. those of the case the plane was built from) are kept as they
    are; every other foil is written as ``<foil name>.dat`` to ``foil_dir`` with its hinges (an existing
    file with other contents is only replaced with ``overwrite``). A NURBS fuselage becomes a
    ``FuseCase``; other fuselage types cannot be described. Wings are written in the form ``build_plane``
    accepts, with the same strips: a section followed by one at the same y is dropped (the core skips
    the empty strip between them, the second section defines the strip after it) and the panel counts
    of the tip section, which starts no strip, are raised to at least 1.
    """

    def __init__(
        self,
        plane: Plane,
        foil_dir: Path | None = None,
        known_foils: Sequence[FoilCase] = (),
        overwrite: bool = False,
    ) -> None:
        self._plane = plane
        self._foil_dir = foil_dir
        self._known_foils = {foil.name: foil for foil in known_foils}
        self._overwrite = overwrite
        self._flap_names = [flap.name for flap in plane.flaps]
        self._mixes: dict[str, MixCase] = {}
        self._written_foils: dict[str, str] = {}

    def export(self, polars: Sequence[PlanePolar] = ()) -> Case:
        """The case of the plane and the given polars of it.

        Raises:
            CaseError: If the plane has a fuselage other than a NURBS one, a foil is unknown without
                ``foil_dir``, a polar belongs to another plane or two controls share a name with different gains.
        """
        plane_case = self.plane_case()
        paths = [f"polars[{i}]" for i in range(len(polars))]
        records = [self._record(polar, path) for polar, path in zip(polars, paths)]
        for record, path in zip(records, paths):
            self._register_controls(record, path)
        polar_cases = tuple(
            self._polar_from_record(polar.name, record, path) for polar, record, path in zip(polars, records, paths)
        )
        return Case(
            foils=self._foil_cases(plane_case),
            plane=plane_case,
            mixes=self.mixes,
            polars=polar_cases,
        )

    @property
    def mixes(self) -> tuple[MixCase, ...]:
        """Mixes collected from the controls of the T7 polars described so far."""
        return tuple(self._mixes.values())

    def plane_case(self) -> PlaneCase:
        """Wings, fuselage and point masses of the plane."""
        try:
            wings, masses, fuse = plane_inputs(self._plane)
        except ValueError as error:
            raise CaseError("plane", str(error)) from error
        return PlaneCase(
            name=self._plane.name,
            wings=tuple(_wing_case(wing, f"plane.wings[{i}]") for i, wing in enumerate(wings)),
            fuse=_fuse_case(fuse) if fuse is not None else None,
            point_masses=tuple(_point_mass_case(mass) for mass in masses),
            thick_surfaces=self._plane.thick_surfaces,
        )

    def polar_case(self, polar: PlanePolar, path: str = "polar") -> PolarCase:
        """Description of a polar of the plane; T7 controls are collected as mixes."""
        record = self._record(polar, path)
        self._register_controls(record, path)
        return self._polar_from_record(polar.name, record, path)

    def _record(self, polar: PlanePolar, path: str) -> PolarInput:
        if polar.plane_name != self._plane.name:
            raise CaseError(path, f"polar {polar.name!r} belongs to plane {polar.plane_name!r}")
        try:
            return plane_polar_input(polar)
        except ValueError as error:
            raise CaseError(path, str(error)) from error

    def _polar_from_record(self, name: str, record: PolarInput, path: str) -> PolarCase:
        options = self._options(name, record, path)
        builders = {
            CONTROL_POLAR_TYPE: self._control_polar,
            STABILITY_POLAR_TYPE: self._stability_polar,
        }
        builder = builders.get(record.type, self._fixed_flaps_polar)
        return builder(record, options, path)

    def _options(self, name: str, record: PolarInput, path: str) -> PolarOptions:
        self._check_mesh(record, path)
        return {
            "name": name,
            "method": AnalysisMethod(record.method),
            "viscous_drag": _viscous_drag(record),
            "ncrit": record.ncrit,
            "xtr_top": record.xtr_top,
            "xtr_bot": record.xtr_bot,
            "transition_at_hinge": record.transition_at_hinge,
            "density": record.density,
            "kinematic_viscosity": record.kinematic_viscosity,
            "ground_height": record.ground_height if record.ground_effect else None,
            "reference": ReferenceDimensions(record.reference),
            "reference_dimensions": _custom_dimensions(record),
            "include_other_wing_areas": record.include_other_wing_areas,
            "inertia": _inertia(record),
        }

    def _check_mesh(self, record: PolarInput, path: str) -> None:
        if record.thin_surfaces == self._plane.thick_surfaces:
            surfaces = "thin" if record.thin_surfaces else "thick"
            raise CaseError(
                f"{path}.thin_surfaces",
                f"the polar uses {surfaces} surfaces; load the plane with thick_surfaces={not record.thin_surfaces}",
            )

    def _flap_values(self, values: Sequence[float], path: str) -> dict[str, float]:
        return {name: value for name, value in _named(self._flap_names, values, path) if value != 0.0}

    def _fixed_flaps_polar(self, record: PolarInput, options: PolarOptions, path: str) -> PolarCase:
        flaps = self._flap_values(_flat(record.flap_angles), f"{path}.flaps")
        by_type: dict[int, PolarCase] = {
            1: FixedSpeedPolarCase(
                type="fixed_speed",
                velocity=record.velocity,
                beta=record.beta,
                flaps=flaps,
                **options,
            ),
            2: FixedLiftPolarCase(type="fixed_lift", beta=record.beta, flaps=flaps, **options),
            3: GlidePolarCase(type="glide", beta=record.beta, flaps=flaps, **options),
            4: FixedAlphaPolarCase(
                type="fixed_alpha",
                alpha=record.alpha,
                beta=record.beta,
                flaps=flaps,
                **options,
            ),
            5: SideslipPolarCase(
                type="sideslip",
                alpha=record.alpha,
                velocity=record.velocity,
                flaps=flaps,
                **options,
            ),
            8: OperatingPointsPolarCase(type="operating_points", flaps=flaps, **options),
        }
        if record.type not in by_type:
            raise CaseError(path, f"polar type {record.type} has no case description")
        return by_type[record.type]

    def _control_polar(self, record: PolarInput, options: PolarOptions, path: str) -> PolarCase:
        velocity, alpha, beta, phi = (_pair(r) for r in record.operating_ranges)
        cog_x, _, cog_z = record.cog
        constants = (record.mass, cog_x, cog_z)
        mass, x_range, z_range = (_varying(r, constant) for r, constant in zip(record.inertia_ranges, constants))
        tilts = [wing[0] for wing in record.angle_ranges]
        flap_ranges = [r for wing in record.angle_ranges for r in wing[1:]]
        return ControlPolarCase(
            type="control",
            velocity=velocity,
            alpha=alpha,
            beta=beta,
            phi=phi,
            mass=mass,
            cog_x=x_range,
            cog_z=z_range,
            tilt=_nonzero_ranges(self._plane.wing_names, tilts, f"{path}.tilt"),
            flaps=_nonzero_ranges(self._flap_names, flap_ranges, f"{path}.flaps"),
            **options,
        )

    def _stability_polar(self, record: PolarInput, options: PolarOptions, path: str) -> PolarCase:
        controls = self._register_controls(record, path)
        gains = self._flap_values(_flat(record.flap_angles), f"{path}.flap_gains")
        matching = next((mix.name for mix in self._mixes.values() if mix.gains == gains), None)
        return StabilityPolarCase(
            type="stability",
            flap_gains=matching if matching is not None else gains,
            controls=controls,
            **options,
        )

    def _register_controls(self, record: PolarInput, path: str) -> tuple[str, ...]:
        if record.type != STABILITY_POLAR_TYPE:
            return ()
        return tuple(
            self._add_mix(name, gains, f"{path}.controls[{i}]") for i, (name, gains) in enumerate(record.avl_controls)
        )

    def _add_mix(self, name: str, plane_wide_gains: Sequence[float], path: str) -> str:
        mix = MixCase(name=name, gains=self._flap_values(plane_wide_gains, path))
        known = self._mixes.setdefault(name, mix)
        if known != mix:
            raise CaseError(path, f"control {name!r} has different gains in two polars")
        return name

    def _foil_cases(self, plane: PlaneCase) -> tuple[FoilCase, ...]:
        exported = [self._exported_foil(name) for name in _foil_names(plane) if name not in self._known_foils]
        return (*self._known_foils.values(), *exported)

    def _exported_foil(self, name: str) -> FoilCase:
        if self._foil_dir is None:
            raise CaseError(
                "foils",
                f"foil {name!r} is not described; give a folder for its .dat file",
            )
        clash = self._written_foils.setdefault(name.casefold(), name)
        if clash != name:
            raise CaseError(
                "foils",
                f"foils {clash!r} and {name!r} would share one file on case-insensitive systems",
            )
        try:
            foil = Foil.find(name)
        except ValueError as error:
            raise CaseError("foils", str(error)) from error
        return export_foil(foil, self._foil_dir, self._overwrite)


def export_foil(foil: Foil, folder: Path, overwrite: bool = False) -> FoilCase:
    """Write the foil as ``<name>.dat`` to ``folder`` (created if needed), described by that file and its hinges.

    Raises:
        CaseError: If the foil name cannot be a file name, or the file exists with other contents and
            ``overwrite`` is not set.
    """
    if not foil.name or any(c in foil.name for c in FORBIDDEN_FILE_CHARACTERS) or foil.name in (".", ".."):
        raise CaseError("foils", f"foil name {foil.name!r} cannot be used as a file name")
    file = folder / f"{foil.name}{DAT_SUFFIX}"
    contents = foil.to_dat()
    if not overwrite and file.exists() and file.read_text(encoding="utf-8") != contents:
        raise CaseError(
            "foils",
            f"{file} exists with other contents; allow overwriting to replace it",
        )
    folder.mkdir(parents=True, exist_ok=True)
    file.write_text(contents, encoding="utf-8")
    return FoilCase(
        name=foil.name,
        dat=str(file.resolve()),
        te_flap_hinge=_hinge(foil.te_hinge),
        le_flap_hinge=_hinge(foil.le_hinge),
    )


def case_from_plane(
    plane: Plane,
    polars: Sequence[PlanePolar] = (),
    foil_dir: str | Path | None = None,
    known_foils: Sequence[FoilCase] = (),
    overwrite: bool = False,
) -> Case:
    """Case of a plane and some of its polars; see ``CaseExporter``.

    Raises:
        CaseError: If the plane or a polar cannot be described.
    """
    folder = None if foil_dir is None else Path(foil_dir)
    return CaseExporter(plane, folder, known_foils, overwrite).export(polars)


def case_from_project(
    path: str | Path,
    foil_dir: str | Path,
    plane_name: str | None = None,
    thick_surfaces: bool = False,
    overwrite: bool = False,
) -> Case:
    """Case of a plane and all its polars from a .fl5 project; replaces the database like ``load_project``.

    Raises:
        CaseError: If the project has no such plane (or several planes and no name is given).
    """
    plane, polars = project_plane(load_project(str(path), thick_surfaces), plane_name)
    return case_from_plane(plane, polars, foil_dir, overwrite=overwrite)


def project_plane(contents: ProjectContents, plane_name: str | None = None) -> tuple[Plane, list[PlanePolar]]:
    """The plane of a loaded project (by name, or its only plane) and the polars of that plane.

    Raises:
        CaseError: If the project has no such plane, or several planes and no name is given.
    """
    planes = [plane for plane in contents.planes if plane_name in (None, plane.name)]
    if len(planes) != 1:
        names = ", ".join(plane.name for plane in contents.planes) or "none"
        raise CaseError("plane", f"choose one plane of the project by name; planes: {names}")
    return planes[0], [polar for polar in contents.plane_polars if polar.plane_name == planes[0].name]


def relative_paths(case: Case, folder: Path) -> Case:
    """Case with ``dat`` paths inside ``folder`` written relative to it, for a case file saved there."""

    def relative(name: str | None) -> str | None:
        if name is None:
            return None
        file = Path(name)
        return str(file.relative_to(folder.resolve())) if file.is_relative_to(folder.resolve()) else name

    return replace(case, foils=tuple(replace(foil, dat=relative(foil.dat)) for foil in case.foils))


def _foil_names(plane: PlaneCase) -> list[str]:
    names: list[str] = []
    for wing in plane.wings:
        for section in wing.sections:
            for name in (section.foil, section.left_foil):
                if name is not None and name not in names:
                    names.append(name)
    return names


def _hinge(hinge: tuple[float, float] | None) -> Hinge | None:
    return None if hinge is None else Hinge(x_hinge=hinge[0], y_hinge=hinge[1])


def _varying(values: Sequence[float], constant: float) -> Range | None:
    pair = _pair(values)
    return None if pair == (constant, constant) else pair


def _nonzero_ranges(names: Sequence[str], ranges: Sequence[Sequence[float]], path: str) -> dict[str, Range]:
    pairs = [(name, _pair(r)) for name, r in _named(names, ranges, path)]
    return {name: pair for name, pair in pairs if pair != (0.0, 0.0)}


def _named[T](names: Sequence[str], values: Sequence[T], path: str) -> list[tuple[str, T]]:
    if len(names) != len(values):
        raise CaseError(path, f"the core reports {len(values)} values for {len(names)} names")
    return list(zip(names, values))


def _flat(per_wing: Sequence[Sequence[float]]) -> list[float]:
    return [value for wing in per_wing for value in wing]


def _custom_dimensions(record: PolarInput) -> Vector3 | None:
    if record.reference != ReferenceDimensions.CUSTOM.value:
        return None
    return (record.reference_area, record.reference_span, record.reference_chord)


def _inertia(record: PolarInput) -> InertiaCase | None:
    if record.plane_inertia:
        return None
    ixx, iyy, izz, ixz = record.inertia_tensor
    return InertiaCase(mass=record.mass, cog=record.cog, ixx=ixx, iyy=iyy, izz=izz, ixz=ixz)


def _pair(values: Sequence[float]) -> Range:
    low, high = values
    return (float(low), float(high))


def _viscous_drag(record: PolarInput) -> ViscousDrag:
    if not record.viscous:
        return ViscousDrag.NONE
    return ViscousDrag.ON_THE_FLY if record.viscous_on_the_fly else ViscousDrag.INTERPOLATED


def _wing_case(record: WingInput, path: str) -> WingCase:
    if record.symmetric and any(section.left_foil != section.right_foil for section in record.sections):
        raise CaseError(path, f"symmetric wing {record.name!r} has other foils on its left side")
    wing_type = WingType(record.type)
    is_fin = wing_type == WingType.FIN
    return WingCase(
        name=record.name,
        type=wing_type,
        sections=tuple(_section_case(section) for section in _buildable_sections(record.sections)),
        position=record.position,
        rx=record.rx,
        ry=record.ry,
        symmetric=record.symmetric,
        two_sided=None if record.two_sided == (not is_fin) else record.two_sided,
        closed_inner_side=None if record.closed_inner_side == is_fin else record.closed_inner_side,
        tip_strips=record.tip_strips,
        structural_mass=record.structural_mass,
        point_masses=tuple(_point_mass_case(mass) for mass in record.point_masses),
    )


def _buildable_sections(sections: Sequence[SectionInput]) -> list[SectionInput]:
    kept = [
        section
        for section, after in zip(sections, [*sections[1:], None])
        if after is None or after.y - section.y > MIN_SECTION_GAP
    ]
    tip = kept[-1]
    tip.nx, tip.ny = max(tip.nx, 1), max(tip.ny, 1)
    return kept


def _section_case(record: SectionInput) -> SectionCase:
    return SectionCase(
        y=record.y,
        chord=record.chord,
        foil=record.right_foil,
        offset=record.offset,
        dihedral=record.dihedral,
        twist=record.twist,
        nx=record.nx,
        ny=record.ny,
        x_distribution=PanelDistribution(record.x_distribution),
        y_distribution=PanelDistribution(record.y_distribution),
        left_foil=None if record.left_foil == record.right_foil else record.left_foil,
    )


def _point_mass_case(record: PointMassInput) -> PointMassCase:
    return PointMassCase(mass=record.mass, position=record.position, tag=record.tag)


def _fuse_case(record: FuseInput) -> FuseCase:
    return FuseCase(
        name=record.name,
        frames=tuple(_frame_case(frame) for frame in record.frames),
        position=record.position,
        x_panels=record.x_panels,
        hoop_panels=record.hoop_panels,
        u_degree=record.u_degree,
        v_degree=record.v_degree,
        u_edge_weight=record.u_edge_weight,
        v_edge_weight=record.v_edge_weight,
        bunch_amplitude=record.bunch_amplitude,
        bunch_distribution=record.bunch_distribution,
        structural_mass=record.structural_mass,
        point_masses=tuple(_point_mass_case(mass) for mass in record.point_masses),
    )


def _frame_case(record: FrameInput) -> FrameCase:
    return FrameCase(x=record.x, points=tuple(record.points), x_panels=record.x_panels, angle=record.angle)
