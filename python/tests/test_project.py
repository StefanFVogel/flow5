"""Project files (.fl5) and XML export (#5, E7) through the core's existing readers and writers."""

from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray
from test_analysis import PITCH, ROLL
from test_geometry import ELEVON_FOIL, PYTHON_PLANE_NAME, ROOT_FOIL, build_flying_wing
from test_plane_run import ELEVON_HINGE, MAX_THREADS, make_flying_wing

import flow5

T7_NAME = "T7"
T1_NAME = "T1"
CONTROL = -3.0
T1_VELOCITY = 12.0
T1_ALPHAS = [0.0, 4.0]
XML_DIGITS_TOLERANCE = 1e-5  # relative; the XML writer prints %g (6 significant digits)
RELOAD_TOLERANCE = 2e-4  # relative; trimmed alpha moves by up to 1.1e-4 after a .fl5 reload (repanelled foils, #31)


def make_project() -> tuple[flow5.Plane, flow5.PlanePolar, flow5.PlanePolar]:
    make_flying_wing()
    plane = build_flying_wing()
    t7 = flow5.create_polar(plane, flow5.StabilityPolar(flap_gains=PITCH, controls=[PITCH, ROLL]), T7_NAME)
    t1 = flow5.create_polar(
        plane, flow5.FixedSpeedPolar(velocity=T1_VELOCITY, flaps={"Main wing_flap_1": -2.0}), T1_NAME
    )
    return plane, t7, t1


def named[T: (flow5.Foil, flow5.Plane, flow5.PlanePolar)](handles: list[T], name: str) -> T:
    return {handle.name: handle for handle in handles}[name]


@pytest.fixture
def reloaded(tmp_path: Path) -> tuple[flow5.FlightState, NDArray[np.float64], flow5.ProjectContents]:
    plane, t7, t1 = make_project()
    trimmed = flow5.trimmed_state(plane, t7, CONTROL, max_threads=MAX_THREADS)
    t1_cl = flow5.run(plane, t1, T1_ALPHAS, max_threads=MAX_THREADS).table["cl"]
    path = tmp_path / "flying_wing.fl5"
    flow5.save_project(str(path))
    contents = flow5.load_project(str(path))
    with pytest.raises(RuntimeError, match="no longer exists"):
        _ = plane.name
    return trimmed, t1_cl, contents


def test_project_keeps_hinges_flaps_and_results(
    reloaded: tuple[flow5.FlightState, NDArray[np.float64], flow5.ProjectContents],
) -> None:
    _, t1_cl, contents = reloaded
    foil = named(contents.foils, ELEVON_FOIL)
    plane = named(contents.planes, PYTHON_PLANE_NAME)
    t1 = named(contents.plane_polars, T1_NAME)

    assert foil.te_hinge == pytest.approx(ELEVON_HINGE)
    assert [flap.name for flap in plane.flaps] == ["Main wing_flap_1", "Main wing_flap_2"]
    assert t1.flap_angles(0) == [-2.0, 0.0]
    assert t1.data()["CL"] == pytest.approx(t1_cl)


def test_reloaded_project_runs_again(
    reloaded: tuple[flow5.FlightState, NDArray[np.float64], flow5.ProjectContents],
) -> None:
    trimmed, _, contents = reloaded
    plane = named(contents.planes, PYTHON_PLANE_NAME)
    t7 = named(contents.plane_polars, T7_NAME)

    again = flow5.trimmed_state(plane, t7, CONTROL, max_threads=MAX_THREADS)
    assert again.alpha == pytest.approx(trimmed.alpha, rel=RELOAD_TOLERANCE)
    assert again.flaps == trimmed.flaps
    assert flow5.trimmed_state(plane, t7, CONTROL + 1.0, max_threads=MAX_THREADS).alpha < trimmed.alpha


def test_reload_recomputes_bitwise_without_repanelled_foils(tmp_path: Path) -> None:
    """The reload deviation comes from Foil.repanel (#31): without it, results after loading are identical."""
    flow5.Foil.naca(10, panels=150, name=ROOT_FOIL)
    flow5.Foil.naca(10, panels=150, name=ELEVON_FOIL).set_te_flap(*ELEVON_HINGE)
    spec = flow5.FixedSpeedPolar(velocity=T1_VELOCITY, flaps={"Main wing_flap_1": -2.0})
    plane = build_flying_wing()
    before = flow5.run(plane, flow5.create_polar(plane, spec, T1_NAME), T1_ALPHAS, max_threads=MAX_THREADS)
    path = tmp_path / "plain_foils.fl5"
    flow5.save_project(str(path))
    reloaded = named(flow5.load_project(str(path)).planes, PYTHON_PLANE_NAME)

    after = flow5.run(reloaded, flow5.create_polar(reloaded, spec, "again"), T1_ALPHAS, max_threads=MAX_THREADS)
    assert after.table["cl"].tolist() == before.table["cl"].tolist()


def test_load_project_errors(tmp_path: Path) -> None:
    make_project()
    broken = tmp_path / "broken.fl5"
    broken.write_bytes(b"not a project")

    with pytest.raises(ValueError, match="project file not found"):
        flow5.load_project(str(tmp_path / "missing.fl5"))
    assert ROOT_FOIL in flow5.foil_names()
    with pytest.raises(ValueError, match="cannot read the project"):
        flow5.load_project(str(broken))
    assert flow5.foil_names() == []
    assert flow5.plane_names() == []


def test_plane_and_polar_xml_export_round_trip(tmp_path: Path) -> None:
    plane, _, t1 = make_project()
    plane.to_xml(str(tmp_path / "plane.xml"))
    t1.to_xml(str(tmp_path / "t1.xml"))

    copy = flow5.Plane.from_xml(str(tmp_path / "plane.xml"), name="copy")
    polar = flow5.PlanePolar.from_xml(str(tmp_path / "t1.xml"), copy)

    assert copy.projected_span == pytest.approx(plane.projected_span)
    assert copy.projected_area == pytest.approx(plane.projected_area)
    assert copy.mac == pytest.approx(plane.mac)
    assert copy.total_mass == pytest.approx(plane.total_mass)
    assert copy.cog == pytest.approx(plane.cog)
    assert [flap.name for flap in copy.flaps] == [flap.name for flap in plane.flaps]
    assert polar.type == t1.type
    assert polar.velocity == pytest.approx(T1_VELOCITY)


def test_control_polar_xml_export_keeps_fractional_ranges(tmp_path: Path) -> None:
    plane, _, _ = make_project()
    spec = flow5.ControlPolar(velocity=(12.5, 12.5), alpha=(2.5, 2.5), mass=(0.85, 0.85), cog_x=(0.215, 0.215))
    t6 = flow5.create_polar(plane, spec, "T6 ranges")
    t6.to_xml(str(tmp_path / "t6.xml"))
    copy = flow5.PlanePolar.from_xml(str(tmp_path / "t6.xml"), plane, name="T6 copy")

    original = flow5.run(plane, t6, [0.0]).points[0]
    reread = flow5.run(plane, copy, [0.0]).points[0]

    assert (reread.velocity, reread.alpha, reread.mass) == pytest.approx((12.5, 2.5, 0.85))
    assert reread.cm == pytest.approx(original.cm, rel=XML_DIGITS_TOLERANCE)


def test_plane_xml_export_writes_the_foils_beside_it(tmp_path: Path) -> None:
    plane, _, _ = make_project()
    area = plane.projected_area
    plane.to_xml(str(tmp_path / "plane.xml"))
    flow5.reset()

    for name in (ROOT_FOIL, ELEVON_FOIL):
        flow5.Foil.from_dat(str(tmp_path / f"{name}.dat"), name=name)
    copy = flow5.Plane.from_xml(str(tmp_path / "plane.xml"))

    assert copy.projected_area == pytest.approx(area)
    assert copy.flaps == []


def test_xml_export_needs_a_writable_path(tmp_path: Path) -> None:
    plane, _, _ = make_project()
    target = tmp_path / "missing" / "plane.xml"
    with pytest.raises(RuntimeError, match="cannot open"):
        plane.to_xml(str(target))
    assert not target.parent.exists()


def test_xml_export_rejects_foil_names_that_are_paths(tmp_path: Path) -> None:
    traversal = "../outside"
    flow5.Foil.naca(10, panels=200, name=traversal)
    sections = [flow5.Section(y=0.0, chord=0.3, foil=traversal), flow5.Section(y=1.0, chord=0.2, foil=traversal)]
    plane = flow5.build_plane("traversal", [flow5.WingSpec("Wing", sections=sections)])
    target = tmp_path / "export" / "plane.xml"
    target.parent.mkdir()

    with pytest.raises(ValueError, match="cannot be used as a file name"):
        plane.to_xml(str(target))
    assert not target.exists()
    assert not (tmp_path / "outside.dat").exists()


def test_xml_export_reports_foil_files_it_cannot_write(tmp_path: Path) -> None:
    plane, _, _ = make_project()
    (tmp_path / f"{ELEVON_FOIL}.dat").mkdir()

    with pytest.raises(RuntimeError, match="writing the foil file"):
        plane.to_xml(str(tmp_path / "plane.xml"))
