// Python bindings for the flow5 3D core: planes and plane polars read with the
// existing XML readers (flow5-io-lib), conforming fuselage meshes and PlaneTask runs.
// Ownership and locking: see session.h.

#include <algorithm>
#include <cmath>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <tuple>
#include <vector>

#include <gmsh.h>
#include <nanobind/nanobind.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <api.h>
#include <flow5-io.h>
#include <objects2d.h>
#include <objects3d.h>
#include <panelanalysis.h>
#include <planeopp.h>
#include <planepolar.h>
#include <planetask.h>
#include <planexfl.h>
#include <wingxfl.h>

#include "session.h"

namespace flow5py
{

namespace
{

constexpr int MAX_THREADS = 256;
constexpr int MAX_OPPS_PER_RUN = 200; // each 3D point solves a dense panel system
constexpr int MAX_GMSH_CURVATURE_ELEMENTS = 360;
constexpr double MIN_FUSE_MESH_SIZE = 1.0e-3; // m; finer fuselage meshes make the dense panel solve impractical
// PlanePolar::addPlaneOpPointData merges points closer than this; Objects3d::insertPlaneOpp
// replaces (deletes) stored points closer than 0.0005 deg, which would leave this run's list dangling
constexpr double OPP_ALPHA_MERGE_TOLERANCE = 1.0e-3; // deg

struct PlaneHandle
{
    std::string name;
    bool thick_surfaces; // mesh type built by makePlane(); the polar must match
    std::uint64_t session;

    PlaneXfl *get() const
    {
        ensure_idle();
        auto *plane = session == g_session ? dynamic_cast<PlaneXfl *>(Objects3d::plane(name)) : nullptr;
        if (!plane)
            throw std::runtime_error("plane '" + name + "' no longer exists (deleted or session reset)");
        return plane;
    }
};

struct PlanePolarHandle
{
    std::string plane_name;
    std::string name;
    std::uint64_t session;

    PlanePolar *get() const
    {
        ensure_idle();
        Plane const *plane = session == g_session ? Objects3d::plane(plane_name) : nullptr;
        PlanePolar *polar = plane ? Objects3d::wPolar(plane, name) : nullptr;
        if (!polar)
            throw std::runtime_error("plane polar '" + name + "' of plane '" + plane_name +
                                     "' no longer exists (deleted or session reset)");
        return polar;
    }
};

struct PlaneOppResult
{
    double alpha, ctrl, velocity, cl, cd, cm;
    std::vector<std::vector<double>> flap_moments; // [wing][flap], N.m about the hinge axis
};

void ensure_foils_exist(PlaneXfl const *plane)
{
    for (int iw = 0; iw < plane->nWings(); ++iw)
    {
        WingXfl const *wing = plane->wingAt(iw);
        for (int is = 0; is < wing->nSections(); ++is)
            for (std::string const &foil : {wing->leftFoilName(is), wing->rightFoilName(is)})
                if (!Objects2d::foilExists(foil))
                    throw std::invalid_argument("wing '" + wing->name() + "' uses foil '" + foil +
                                                "', which is not in the database; create it first");
    }
}

PlaneHandle load_plane(std::string const &path, std::optional<std::string> const &name, bool thick_surfaces)
{
    ensure_idle();
    ensure_file(path, "plane");
    std::string log;
    std::unique_ptr<PlaneXfl> plane(io::importPlaneFromXML(path, log));
    if (!plane)
        throw std::invalid_argument("cannot read a plane from " + path + ":\n" + log);
    std::string const plane_name = name.value_or(plane->name());
    if (plane_name.empty() || Objects3d::plane(plane_name))
        throw std::invalid_argument(plane_name.empty() ? "plane name must not be empty"
                                                       : "a plane named '" + plane_name + "' already exists");
    ensure_foils_exist(plane.get());

    plane->setName(plane_name);
    plane->makePlane(thick_surfaces, false, true); // triangular mesh, default (non-conforming) fuselage mesh
    Objects3d::insertPlane(plane.release());
    return {plane_name, thick_surfaces, g_session};
}

// started on first use; the OpenBLAS build has no MKL threading conflict (see PlaneRun4)
void ensure_gmsh()
{
    static std::once_flag once;
    std::call_once(once, [] {
        gmsh::initialize(0, nullptr, false, false);
        gmsh::option::setNumber("General.Terminal", 0);
        gmsh::option::setNumber("Geometry.OCCParallel", 1.0);
        gmsh::option::setNumber("General.NumThreads", 0);
    });
}

std::string mesh_fuse(PlaneHandle const &handle, std::vector<int> const &wings, int n_curvature, double min_size,
                      double max_size)
{
    PlaneXfl *plane = handle.get();
    if (plane->nFuse() == 0)
        throw std::invalid_argument("plane '" + handle.name + "' has no fuselage");
    std::vector<int> sorted(wings);
    std::sort(sorted.begin(), sorted.end());
    if (std::adjacent_find(sorted.begin(), sorted.end()) != sorted.end() ||
        std::any_of(wings.begin(), wings.end(), [&](int iw) { return iw < 0 || iw >= plane->nWings(); }))
        throw std::invalid_argument("wings must be distinct indexes in [0, " + std::to_string(plane->nWings()) + ")");
    if (n_curvature < 1 || n_curvature > MAX_GMSH_CURVATURE_ELEMENTS || !(min_size >= MIN_FUSE_MESH_SIZE) || !(max_size >= min_size) ||
        !std::isfinite(max_size))
        throw std::invalid_argument("require 1 <= n_curvature <= " + std::to_string(MAX_GMSH_CURVATURE_ELEMENTS) +
                                    " and " + std::to_string(MIN_FUSE_MESH_SIZE) + " <= min_size <= max_size [m]");

    ensure_gmsh();
    Fuse *fuse = plane->fuse(0);
    fuse->setGmshNCurvature(n_curvature);
    fuse->setGmshMinSize(min_size);
    fuse->setGmshMaxSize(max_size);
    std::string log;
    {
        AnalysisGuard guard;
        nb::gil_scoped_release release;
        plane::meshFuse(plane, wings, handle.thick_surfaces, gmesh::FRONTALDELAUNAY, log, "");
    }
    // plane::meshFuse only logs Gmsh failures
    if (fuse->nPanel3() == 0)
        throw std::runtime_error("fuselage meshing failed:\n" + log);
    return log;
}

std::vector<int> flap_counts(PlaneXfl const *plane)
{
    std::vector<int> counts;
    for (int iw = 0; iw < plane->nWings(); ++iw)
        counts.push_back(plane->wingAt(iw)->nFlaps());
    return counts;
}

PlanePolarHandle load_plane_polar(std::string const &path, PlaneHandle const &plane_handle,
                                  std::optional<std::string> const &name)
{
    PlaneXfl const *plane = plane_handle.get();
    ensure_file(path, "plane polar");
    std::string log;
    std::unique_ptr<PlanePolar> polar(io::importAnalysisFromXML(path, log));
    if (!polar)
        throw std::invalid_argument("cannot read a plane polar from " + path + ":\n" + log);
    std::string const polar_name = name.value_or(polar->name());
    if (polar_name.empty() || Objects3d::wPolar(plane, polar_name))
        throw std::invalid_argument(polar_name.empty() ? "polar name must not be empty"
                                                       : "plane '" + plane->name() + "' already has a polar named '" +
                                                             polar_name + "'");
    // the plane name in the file is ignored: the polar is attached to the given plane
    polar->setName(polar_name);
    polar->setPlaneName(plane->name());
    polar->resizeFlapCtrls(plane); // one flap control per wing and flap of this plane
    Objects3d::insertPlanePolar(polar.release());
    return {plane->name(), polar_name, g_session};
}

PlanePolar *editable_polar(PlanePolarHandle const &handle)
{
    PlanePolar *polar = handle.get();
    if (polar->hasPoints())
        throw std::runtime_error("polar '" + handle.name + "' already has results; load a new polar to change it");
    return polar;
}

void set_flap_angles(PlanePolarHandle const &handle, int wing, std::vector<double> const &angles)
{
    PlanePolar *polar = editable_polar(handle);
    if (wing < 0 || wing >= polar->nFlapCtrls())
        throw std::invalid_argument("wing index out of range [0, " + std::to_string(polar->nFlapCtrls()) + ")");
    AngleControl &ctrl = polar->flapCtrls(wing);
    if (int(angles.size()) != ctrl.nValues() ||
        !std::all_of(angles.begin(), angles.end(), [](double a) { return std::isfinite(a); }))
        throw std::invalid_argument("wing " + std::to_string(wing) + " has " + std::to_string(ctrl.nValues()) +
                                    " flap(s); pass one finite angle [deg] per flap");
    for (int i = 0; i < ctrl.nValues(); ++i)
        ctrl.setValue(i, angles[std::size_t(i)]);
}

std::vector<double> flap_angles(PlanePolarHandle const &handle, int wing)
{
    PlanePolar const *polar = handle.get();
    if (wing < 0 || wing >= polar->nFlapCtrls())
        throw std::invalid_argument("wing index out of range [0, " + std::to_string(polar->nFlapCtrls()) + ")");
    std::vector<double> angles;
    for (int i = 0; i < polar->flapCtrls(wing).nValues(); ++i)
        angles.push_back(polar->flapAngleValue(wing, i));
    return angles;
}

using PlanePolarData = nb::typed<nb::dict, std::string, Array1d>;

PlanePolarData plane_polar_data(PlanePolarHandle const &handle)
{
    PlanePolar const *polar = handle.get();
    PlanePolarData data;
    for (int iv = 0; iv < PlanePolar::variableCount(); ++iv)
    {
        std::vector<double> values;
        for (int i = 0; i < polar->dataSize(); ++i)
            values.push_back(polar->variable(iv, i));
        data[nb::str(PlanePolar::variableName(iv).c_str())] = to_numpy(values);
    }
    return data;
}

void validate_alphas(std::vector<double> const &alphas)
{
    if (alphas.empty() || alphas.size() > std::size_t(MAX_OPPS_PER_RUN))
        throw std::invalid_argument("pass 1 to " + std::to_string(MAX_OPPS_PER_RUN) + " angles of attack");
    if (!std::all_of(alphas.begin(), alphas.end(), [](double a) { return std::isfinite(a); }))
        throw std::invalid_argument("angles of attack must be finite");
    std::vector<double> sorted(alphas);
    std::sort(sorted.begin(), sorted.end());
    if (std::adjacent_find(sorted.begin(), sorted.end(),
                           [](double a, double b) { return b - a < OPP_ALPHA_MERGE_TOLERANCE; }) != sorted.end())
        throw std::invalid_argument("angles of attack must differ by at least " +
                                    std::to_string(OPP_ALPHA_MERGE_TOLERANCE) + " deg");
}

std::vector<PlaneOppResult> collect_results(std::vector<PlaneOpp *> const &opps)
{
    std::vector<PlaneOppResult> results;
    for (PlaneOpp const *opp : opps)
    {
        AeroForces const &af = opp->aeroForces();
        PlaneOppResult result{opp->alpha(), opp->ctrl(), opp->QInf(), af.CL(), af.CD(), af.Cm(), {}};
        for (int iw = 0; iw < opp->nWOpps(); ++iw)
            result.flap_moments.push_back(opp->WOpp(iw).m_FlapMoment);
        results.push_back(std::move(result));
    }
    return results;
}

std::vector<PlaneOppResult> run_plane(PlaneHandle const &plane_handle, PlanePolarHandle const &polar_handle,
                                      std::vector<double> const &alphas, int max_threads)
{
    PlaneXfl *plane = plane_handle.get();
    PlanePolar *polar = polar_handle.get();
    if (polar_handle.plane_name != plane_handle.name)
        throw std::invalid_argument("polar '" + polar_handle.name + "' belongs to plane '" + polar_handle.plane_name +
                                    "'");
    if (!polar->isFixedSpeedPolar())
        throw std::invalid_argument("only fixed-speed (type 1) plane polars are supported so far");
    if (polar->bThinSurfaces() == plane_handle.thick_surfaces)
        throw std::invalid_argument(std::string("the polar uses ") + (polar->bThinSurfaces() ? "thin" : "thick") +
                                    " surfaces, but the plane mesh was built for the other kind (thick_surfaces)");
    validate_alphas(alphas);
    if (max_threads < 1 || max_threads > MAX_THREADS)
        throw std::invalid_argument("max_threads must be in [1, " + std::to_string(MAX_THREADS) + "]");

    auto task = std::make_unique<PlaneTask>();
    task->outputToStdIO(false);
    task->setKeepOpps(true); // hinge moments are only in the operating points, not in the polar
    task->setObjects(plane, polar);
    task->setComputeDerivatives(false);
    task->setOppList(alphas);
    PanelAnalysis::setMaxThreadCount(max_threads);
    {
        AnalysisGuard guard;
        nb::gil_scoped_release release;
        task->run();
    }
    std::vector<PlaneOppResult> results = collect_results(task->planeOppList());
    for (PlaneOpp *opp : task->planeOppList()) // copied out: free the per-panel data now, not at reset()
        Objects3d::deletePlaneOpp(opp);
    return results;
}

} // namespace

void bind_planes(nb::module_ &m)
{
    nb::class_<PlaneOppResult>(m, "PlaneOpp", "Results of one plane operating point (SI units, angles in deg).")
        .def_ro("alpha", &PlaneOppResult::alpha)
        .def_ro("ctrl", &PlaneOppResult::ctrl)
        .def_ro("velocity", &PlaneOppResult::velocity, "Freestream speed [m/s].")
        .def_ro("cl", &PlaneOppResult::cl)
        .def_ro("cd", &PlaneOppResult::cd)
        .def_ro("cm", &PlaneOppResult::cm)
        .def_ro("flap_moments", &PlaneOppResult::flap_moments,
                "Hinge moments [N.m] per wing and flap (left to right tip); > 0 pushes the trailing edge down.")
        .def("__repr__", [](PlaneOppResult const &r) {
            return "<flow5.PlaneOpp alpha=" + std::to_string(r.alpha) + " cl=" + std::to_string(r.cl) + ">";
        });

    nb::class_<PlaneHandle>(m, "Plane", "Handle to a plane stored in the process-wide object database.")
        .def_static("from_xml", &load_plane, nb::arg("path"), nb::arg("name") = nb::none(),
                    nb::arg("thick_surfaces") = false,
                    "Read a plane with the existing XML reader and build its triangular mesh. The foils it "
                    "references must already exist.")
        .def_prop_ro("name", [](PlaneHandle const &h) { return h.get()->name(); })
        .def_prop_ro("thick_surfaces", [](PlaneHandle const &h) { return h.thick_surfaces; })
        .def_prop_ro("projected_span", [](PlaneHandle const &h) { return h.get()->projectedSpan(); })
        .def_prop_ro("projected_area", [](PlaneHandle const &h) { return h.get()->projectedArea(); })
        .def_prop_ro("mac", [](PlaneHandle const &h) { return h.get()->mac(); })
        .def_prop_ro("total_mass", [](PlaneHandle const &h) { return h.get()->totalMass(); })
        .def_prop_ro("cog",
                     [](PlaneHandle const &h) {
                         Vector3d const cog = h.get()->CoG_t();
                         return std::make_tuple(cog.x, cog.y, cog.z);
                     })
        .def_prop_ro("flap_counts", [](PlaneHandle const &h) { return flap_counts(h.get()); },
                     "Number of trailing-edge flaps per wing.")
        .def("mesh_fuse", &mesh_fuse, nb::arg("wings"), nb::arg("n_curvature"), nb::arg("min_size"),
             nb::arg("max_size"),
             "Replace the fuselage mesh with a Gmsh mesh conforming to the given wings (indexes in file order); "
             "call before the first run. "
             "Releases the GIL while meshing. Returns the meshing log.")
        .def("__repr__", [](PlaneHandle const &h) { return "<flow5.Plane '" + h.name + "'>"; });

    nb::class_<PlanePolarHandle>(m, "PlanePolar", "Handle to a plane polar stored in the process-wide database.")
        .def_static("from_xml", &load_plane_polar, nb::arg("path"), nb::arg("plane"), nb::arg("name") = nb::none(),
                    "Read an analysis definition with the existing XML reader and attach it to the plane "
                    "(the plane name in the file is ignored).")
        .def_prop_ro("name", [](PlanePolarHandle const &h) { return h.get()->name(); })
        .def_prop_ro("plane_name", [](PlanePolarHandle const &h) { return h.get()->planeName(); })
        .def_prop_ro("velocity", [](PlanePolarHandle const &h) { return h.get()->velocity(); })
        .def_prop_ro("thin_surfaces", [](PlanePolarHandle const &h) { return h.get()->bThinSurfaces(); })
        .def_prop_rw(
            "viscous", [](PlanePolarHandle const &h) { return h.get()->isViscous(); },
            [](PlanePolarHandle const &h, bool viscous) { editable_polar(h)->setViscous(viscous); },
            "Viscous drag from foil polars; can only be changed before the first run.")
        .def_prop_ro("size", [](PlanePolarHandle const &h) { return h.get()->dataSize(); })
        .def("flap_angles", &flap_angles, nb::arg("wing"), "Flap deflections [deg] of a wing (left to right tip).")
        .def("set_flap_angles", &set_flap_angles, nb::arg("wing"), nb::arg("angles"),
             "Set the flap deflections [deg] of a wing, one per flap from left to right tip, + = trailing edge "
             "down. Only before the first run.")
        .def("data", &plane_polar_data, "Polar results as a dict of 1-D numpy arrays, keyed by flow5's variable names.")
        .def("export_csv", [](PlanePolarHandle const &h) { return h.get()->exportToString(", "); },
             "Polar header and results in flow5's text export format.")
        .def("__repr__", [](PlanePolarHandle const &h) {
            return "<flow5.PlanePolar '" + h.name + "' of '" + h.plane_name + "'>";
        });

    m.def("run_plane", &run_plane, nb::arg("plane"), nb::arg("polar"), nb::arg("alphas"), nb::arg("max_threads") = 1,
          "Run a panel analysis of the plane at the given angles of attack [deg]. Results are stored in the polar "
          "and returned per operating point; points that fail are missing. Releases the GIL while running.");
    m.def(
        "plane_names",
        []() {
            ensure_idle();
            std::vector<std::string> names;
            for (int i = 0; i < Objects3d::nPlanes(); ++i)
                names.push_back(Objects3d::planeAt(i)->name());
            return names;
        },
        "Names of all planes in the database.");
}

} // namespace flow5py
