"""NURBS fuselage built in Python (#22): the PlaneRun4 fuselage without XML, checked against the XML variant."""

import numpy as np
import pytest
from test_plane_run import (
    FOIL_BUNCHING,
    MAX_THREADS,
    PLANERUN4_ALPHAS,
    PLANERUN4_FOIL_PANELS,
    PLANERUN4_FOIL_POINTS,
    PLANERUN4_FOILS,
    PLANERUN4_FUSE_CURVATURE,
    PLANERUN4_FUSE_MAX_SIZE,
    PLANERUN4_FUSE_MIN_SIZE,
    PLANERUN4_FUSE_WINGS,
    PLANERUN4_XML,
    REFERENCE,
    read_csv,
    significant_digit_tolerance,
)

import flow5
from flow5 import _core
from flow5.geometry import MIN_SECTION_GAP

PYTHON_PLANE_NAME = "PlaneRun4 (Python fuselage)"
PLANERUN4_POLAR_XML = PLANERUN4_XML / "T1-20.0 m_s-TriUniform-ThinSurf.xml"

PLANERUN4_FUSE = flow5.FuseSpec(
    name="xfl_fuse_1",
    structural_mass=0.5,
    frames=[
        flow5.Frame(x=0.000, points=[(0.0, -0.0585)] * 5),
        flow5.Frame(
            x=0.031, points=[(0.0, 0.017162), (0.029, 0.013762), (0.034, -0.06103), (0.029, -0.10183), (0.0, -0.10523)]
        ),
        flow5.Frame(
            x=0.355, points=[(0.0, 0.12005), (0.0728, 0.13026), (0.0962, -0.00234), (0.0884, -0.14514), (0.0, -0.15874)]
        ),
        flow5.Frame(
            x=0.605, points=[(0.0, 0.0783), (0.0312, 0.0579), (0.0468, -0.0032), (0.0312, -0.0644), (0.0, -0.0848)]
        ),
        flow5.Frame(
            x=0.839,
            points=[(0.0, 0.05348), (0.02386, 0.063298), (0.03367, 0.012383), (0.01703, -0.0163), (0.0, -0.0083597)],
        ),
        flow5.Frame(x=1.592, points=[(0.0, 0.065), (0.026, 0.063), (0.031, 0.018), (0.026, -0.016), (0.0, -0.018)]),
        flow5.Frame(x=1.638, points=[(0.0, 0.035), (0.0, 0.029), (0.0, 0.024), (0.0, 0.02), (0.0, 0.015)]),
    ],
)
FUSE_FIELDS = (
    "name",
    "position",
    "x_panels",
    "hoop_panels",
    "u_degree",
    "v_degree",
    "u_edge_weight",
    "v_edge_weight",
    "bunch_amplitude",
    "bunch_distribution",
    "structural_mass",
)
FRAME_FIELDS = ("x", "points", "x_panels", "angle")


def load_planerun4_plane() -> flow5.Plane:
    """Foils and plane of PlaneRun4 read from XML, with the default fuselage mesh."""
    for name, digits in PLANERUN4_FOILS.items():
        flow5.Foil.naca(digits, panels=PLANERUN4_FOIL_POINTS, name=name).repanel(PLANERUN4_FOIL_PANELS, FOIL_BUNCHING)
    return flow5.Plane.from_xml(str(PLANERUN4_XML / "plane.xml"))


def buildable_wing(wing: _core.WingInput) -> _core.WingInput:
    """The XML wing in the stricter form build_plane accepts, with the same strips.

    The PlaneRun4 main wing has two sections at y = 1.4: the strip between them has no length and
    the core skips it, the second section defines the strip after the kink. The elevator tip has
    ny = 0; the tip section starts no strip, so its panel counts are unused.
    """
    sections = wing.sections
    kept = [
        section
        for section, after in zip(sections, [*sections[1:], None])
        if after is None or after.y - section.y > MIN_SECTION_GAP
    ]
    kept[-1].nx, kept[-1].ny = max(kept[-1].nx, 1), max(kept[-1].ny, 1)
    wing.sections = kept
    return wing


def planerun4_records(xml_plane: flow5.Plane) -> tuple[list[_core.WingInput], list[_core.PointMassInput]]:
    """Wing and point mass records of the XML plane that build_plane accepts."""
    wings, masses, _ = _core.plane_inputs(xml_plane)
    return [buildable_wing(wing) for wing in wings], masses


def build_planerun4_with_python_fuse(xml_plane: flow5.Plane) -> flow5.Plane:
    """The wings and masses of the XML plane as records, the fuselage from PLANERUN4_FUSE."""
    wings, masses = planerun4_records(xml_plane)
    return _core.build_plane(PYTHON_PLANE_NAME, wings, masses, False, PLANERUN4_FUSE.to_core())


def assert_same_fuse(actual: _core.FuseInput, expected: _core.FuseInput) -> None:
    for name in FUSE_FIELDS:
        assert getattr(actual, name) == getattr(expected, name), name
    assert len(actual.frames) == len(expected.frames)
    for index, (frame, expected_frame) in enumerate(zip(actual.frames, expected.frames)):
        for name in FRAME_FIELDS:
            assert getattr(frame, name) == getattr(expected_frame, name), f"frames[{index}].{name}"
    assert actual.point_masses == expected.point_masses == []


def test_python_fuselage_equals_xml_fuselage() -> None:
    xml_plane = load_planerun4_plane()
    plane = build_planerun4_with_python_fuse(xml_plane)

    _, _, xml_fuse = _core.plane_inputs(xml_plane)
    _, _, fuse = _core.plane_inputs(plane)
    assert xml_fuse is not None and fuse is not None
    assert_same_fuse(fuse, xml_fuse)
    for attribute in ("projected_span", "projected_area", "mac", "total_mass", "cog"):
        assert getattr(plane, attribute) == getattr(xml_plane, attribute), attribute


def test_python_fuselage_polar_matches_cpp_example() -> None:
    xml_plane = load_planerun4_plane()
    plane = build_planerun4_with_python_fuse(xml_plane)
    plane.mesh_fuse(PLANERUN4_FUSE_WINGS, PLANERUN4_FUSE_CURVATURE, PLANERUN4_FUSE_MIN_SIZE, PLANERUN4_FUSE_MAX_SIZE)
    polar = flow5.PlanePolar.from_xml(str(PLANERUN4_POLAR_XML), plane)
    polar.viscous = False

    flow5.run_plane(plane, polar, PLANERUN4_ALPHAS, max_threads=MAX_THREADS)

    reference = read_csv(REFERENCE / "planerun4_polar.csv")
    data = polar.data()
    assert polar.size == len(reference)
    for column in reference[0]:
        expected = np.array([float(row[column]) for row in reference])
        tolerance = np.array([significant_digit_tolerance(row[column]) for row in reference])
        deviation = np.abs(data[column] - expected)
        assert np.all(deviation <= tolerance), f"{column}: max deviation {deviation.max():.3g}"


def test_build_plane_takes_a_fuse_spec() -> None:
    xml_plane = load_planerun4_plane()
    wing = flow5.WingSpec(
        name="Wing",
        position=(0.45, 0.0, 0.0),
        sections=[flow5.Section(y=0.0, chord=0.3, foil="NACA 2413"), flow5.Section(y=1.0, chord=0.2, foil="NACA 2413")],
    )
    mass = flow5.PointMass(0.2, (0.1, 0.0, 0.0), "Nose weight")
    fuse = flow5.FuseSpec(name="Body", frames=PLANERUN4_FUSE.frames, structural_mass=0.5, point_masses=[mass])

    plane = flow5.build_plane("With fuselage", [wing], fuse=fuse)
    assert plane.name != xml_plane.name

    _, _, record = _core.plane_inputs(plane)
    assert record is not None and record.name == "Body"
    assert [(m.mass, m.position, m.tag) for m in record.point_masses] == [(0.2, (0.1, 0.0, 0.0), "Nose weight")]
    assert plane.total_mass == pytest.approx(0.7)


def test_planes_without_fuselage_have_no_fuse_record() -> None:
    wing = flow5.WingSpec(
        name="Wing",
        sections=[flow5.Section(y=0.0, chord=0.3, foil="NACA 0009"), flow5.Section(y=1.0, chord=0.2, foil="NACA 0009")],
    )
    flow5.Foil.naca(9, name="NACA 0009")

    _, _, fuse = _core.plane_inputs(flow5.build_plane("No fuselage", [wing]))

    assert fuse is None


@pytest.mark.parametrize(
    ("frames", "message"),
    [
        (PLANERUN4_FUSE.frames[:1], "at least 2 frames"),
        ([PLANERUN4_FUSE.frames[2], PLANERUN4_FUSE.frames[1]], "must increase"),
        ([PLANERUN4_FUSE.frames[1], flow5.Frame(x=0.5, points=[(0.0, 0.1), (0.0, -0.1)])], "same number of points"),
        (PLANERUN4_FUSE.frames[:3], "u_degree"),
    ],
)
def test_fuse_spec_rejects_invalid_frames(frames: list[flow5.Frame], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        flow5.FuseSpec(name="Body", frames=frames)


def test_frame_rejects_invalid_points() -> None:
    with pytest.raises(ValueError, match="at least 2 points"):
        flow5.Frame(x=0.0, points=[(0.0, 0.0)])
    with pytest.raises(ValueError, match="finite"):
        flow5.Frame(x=0.0, points=[(0.0, float("nan")), (0.0, 0.0)])


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("v_degree", 5, "v_degree"),
        ("hoop_panels", 0, "hoop_panels"),
        ("bunch_amplitude", 2.0, r"\[0, 1\]"),
        ("u_edge_weight", 0.0, "edge weights"),
        ("name", "", "name must not be empty"),
    ],
)
def test_core_builder_rejects_invalid_fuse_records(field: str, value: object, message: str) -> None:
    wings, masses = planerun4_records(load_planerun4_plane())
    record = PLANERUN4_FUSE.to_core()
    setattr(record, field, value)

    with pytest.raises(ValueError, match=message):
        _core.build_plane(PYTHON_PLANE_NAME, wings, masses, False, record)
    assert PYTHON_PLANE_NAME not in flow5.plane_names()
