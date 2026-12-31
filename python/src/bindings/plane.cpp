/****************************************************************************

    flow5 Python bindings
    Copyright (C) 2026 the flow5 contributors

    This file is part of flow5.

    flow5 is free software: you can redistribute it and/or modify it
    under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License,
    or (at your option) any later version.

    flow5 is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty
    of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
    See the GNU General Public License for more details.

    You should have received a copy of the GNU General Public License
    along with flow5.
    If not, see <https://www.gnu.org/licenses/>.


*****************************************************************************/

// Python bindings for the flow5 3D core: planes and plane polars read with the
// existing XML readers (flow5-io-lib) and conforming fuselage meshes; runs are in analysis.cpp.
// Ownership and locking: see session.h.

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <set>
#include <cmath>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <tuple>
#include <vector>

#include <QFile>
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
#include <planepolar.h>
#include <planexfl.h>
#include <wingxfl.h>
#include <xmlplanepolarwriter.h>
#include <xmlplanewriter.h>

#include "plane_handles.h"
#include "session.h"

namespace flow5py
{

    namespace
    {

        constexpr int MAX_GMSH_CURVATURE_ELEMENTS = 360;
        constexpr double MIN_FUSE_MESH_SIZE = 1.0e-3; // m; finer fuselage meshes make the dense panel solve impractical

        PlaneHandle load_plane(std::string const &path, std::optional<std::string> const &name, bool thick_surfaces)
        {
            ensure_idle();
            ensure_file(path, "plane");
            std::string log;
            std::unique_ptr<PlaneXfl> plane(io::importPlaneFromXML(path, log));
            if(!plane)
                throw std::invalid_argument("cannot read a plane from " + path + ":\n" + log);
            std::string const plane_name = name.value_or(plane->name());
            if(plane_name.empty() || Objects3d::plane(plane_name))
                throw std::invalid_argument(plane_name.empty() ? "plane name must not be empty"
                                                               : "a plane named '" + plane_name + "' already exists");
            plane->setName(plane_name);
            ensure_unique_wing_names(plane.get());
            ensure_foils_exist(plane.get());

            return store_plane(plane.release(), thick_surfaces);
        }


        // started on first use; the OpenBLAS build has no MKL threading conflict (see PlaneRun4)
        void ensure_gmsh()
        {
            static std::once_flag once;
            std::call_once(once, []
                           {
        gmsh::initialize(0, nullptr, false, false);
        gmsh::option::setNumber("General.Terminal", 0);
        gmsh::option::setNumber("Geometry.OCCParallel", 1.0);
        gmsh::option::setNumber("General.NumThreads", 0); });
        }


        std::string mesh_fuse(PlaneHandle const &handle, std::vector<int> const &wings, int n_curvature, double min_size,
                              double max_size, bool discard_results)
        {
            PlaneXfl *plane = handle.get();
            if(plane->nFuse() == 0)
                throw std::invalid_argument("plane '" + handle.name + "' has no fuselage");
            std::vector<int> sorted(wings);
            std::sort(sorted.begin(), sorted.end());
            if(std::adjacent_find(sorted.begin(), sorted.end()) != sorted.end() ||
               std::any_of(wings.begin(), wings.end(), [&](int iw)
                           { return iw < 0 || iw >= plane->nWings(); }))
                throw std::invalid_argument("wings must be distinct indexes in [0, " + std::to_string(plane->nWings()) + ")");
            if(n_curvature < 1 || n_curvature > MAX_GMSH_CURVATURE_ELEMENTS || !(min_size >= MIN_FUSE_MESH_SIZE) || !(max_size >= min_size) ||
               !std::isfinite(max_size))
                throw std::invalid_argument("require 1 <= n_curvature <= " + std::to_string(MAX_GMSH_CURVATURE_ELEMENTS) +
                                            " and " + std::to_string(MIN_FUSE_MESH_SIZE) + " <= min_size <= max_size [m]");
            // as the GUI (XPlane::setModPlane): results of the old geometry go, the polar definitions stay
            if(Objects3d::hasResults(plane))
            {
                if(!discard_results)
                    throw std::runtime_error("plane '" + handle.name + "' has results; pass discard_results=True to " +
                                             "delete them (as the GUI does) or build a new plane");
                Objects3d::deletePlaneResults(plane, false);
            }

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
            if(fuse->nPanel3() == 0)
                throw std::runtime_error("fuselage meshing failed:\n" + log);
            return log;
        }


        std::vector<int> flap_counts(PlaneXfl const *plane)
        {
            std::vector<int> counts;
            for(int iw = 0; iw < plane->nWings(); ++iw)
                counts.push_back(plane->wingAt(iw)->nFlaps());
            return counts;
        }


        template <typename Writer, typename Write>
        void write_xml_file(std::string const &path, Write const &write)
        {
            QFile file(QString::fromStdString(path));
            if(!file.open(QIODevice::WriteOnly | QIODevice::Text))
                throw std::runtime_error("cannot open " + path + " for writing");
            Writer writer(file);
            write(writer);
            bool const failed = writer.hasError();
            file.close();
            if(failed || file.error() != QFileDevice::NoError)
                throw std::runtime_error("writing " + path + " failed");
        }


        std::set<std::string> plane_foil_names(PlaneXfl const *plane)
        {
            std::set<std::string> names;
            for(int iw = 0; iw < plane->nWings(); ++iw)
                for(int is = 0; is < plane->wingAt(iw)->nSections(); ++is)
                    names.insert({plane->wingAt(iw)->leftFoilName(is), plane->wingAt(iw)->rightFoilName(is)});
            return names;
        }


        void ensure_safe_file_name(std::string const &foil)
        {
            bool const unsafe = foil.empty() || foil == "." || foil == ".." ||
                    foil.find_first_of(std::string("/\\:\0", 4)) != std::string::npos;
            if(unsafe)
                throw std::invalid_argument("foil name '" + foil + "' cannot be used as a file name for the XML export");
        }


        /** Foils are referenced by name in the XML, so reading it back keeps the foils (and hinges) already in the
         * database; the '<foil name>.dat' files next to it make the export usable on its own. */
        void write_foil_files(std::filesystem::path const &directory, std::set<std::string> const &foils)
        {
            for(std::string const &name : foils)
            {
                std::string dat;
                Objects2d::foil(name)->exportFoilToDat(dat);
                std::filesystem::path const file = directory / (name + ".dat");
                std::ofstream out(file);
                out << dat;
                out.close();
                if(!out)
                    throw std::runtime_error("writing the foil file " + file.string() + " failed");
            }
        }


        void plane_to_xml(PlaneHandle const &handle, std::string const &path)
        {
            PlaneXfl const *plane = handle.get();
            std::set<std::string> const foils = plane_foil_names(plane);
            for(std::string const &foil : foils)
                ensure_safe_file_name(foil);
            write_xml_file<XmlPlaneWriter>(path, [&](XmlPlaneWriter &writer)
                                           { writer.writeXMLPlane(*plane, false); });
            write_foil_files(std::filesystem::absolute(path).parent_path(), foils);
        }


        void plane_polar_to_xml(PlanePolarHandle const &handle, std::string const &path)
        {
            PlanePolar const *polar = handle.get();
            write_xml_file<XmlPlanePolarWriter>(path, [&](XmlPlanePolarWriter &writer)
                                                { writer.writeXMLWPolar(polar); });
        }


        PlanePolarHandle load_plane_polar(std::string const &path, PlaneHandle const &plane_handle,
                                          std::optional<std::string> const &name)
        {
            PlaneXfl const *plane = plane_handle.get();
            ensure_file(path, "plane polar");
            std::string log;
            std::unique_ptr<PlanePolar> polar(io::importAnalysisFromXML(path, log));
            if(!polar)
                throw std::invalid_argument("cannot read a plane polar from " + path + ":\n" + log);
            std::string const polar_name = name.value_or(polar->name());
            if(polar_name.empty() || Objects3d::wPolar(plane, polar_name))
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
            if(polar->hasPoints())
                throw std::runtime_error("polar '" + handle.name + "' already has results; load a new polar to change it");
            return polar;
        }


        void set_flap_angles(PlanePolarHandle const &handle, int wing, std::vector<double> const &angles)
        {
            PlanePolar *polar = editable_polar(handle);
            if(wing < 0 || wing >= polar->nFlapCtrls())
                throw std::invalid_argument("wing index out of range [0, " + std::to_string(polar->nFlapCtrls()) + ")");
            AngleControl &ctrl = polar->flapCtrls(wing);
            if(int(angles.size()) != ctrl.nValues() ||
               !std::all_of(angles.begin(), angles.end(), [](double a)
                            { return std::isfinite(a); }))
                throw std::invalid_argument("wing " + std::to_string(wing) + " has " + std::to_string(ctrl.nValues()) +
                                            " flap(s); pass one finite angle [deg] per flap");
            for(int i = 0; i < ctrl.nValues(); ++i)
                ctrl.setValue(i, angles[std::size_t(i)]);
        }


        std::vector<double> flap_angles(PlanePolarHandle const &handle, int wing)
        {
            PlanePolar const *polar = handle.get();
            if(wing < 0 || wing >= polar->nFlapCtrls())
                throw std::invalid_argument("wing index out of range [0, " + std::to_string(polar->nFlapCtrls()) + ")");
            std::vector<double> angles;
            for(int i = 0; i < polar->flapCtrls(wing).nValues(); ++i)
                angles.push_back(polar->flapAngleValue(wing, i));
            return angles;
        }


        using PlanePolarData = nb::typed<nb::dict, std::string, Array1d>;

        PlanePolarData plane_polar_data(PlanePolarHandle const &handle)
        {
            PlanePolar const *polar = handle.get();
            PlanePolarData data;
            for(int iv = 0; iv < PlanePolar::variableCount(); ++iv)
            {
                std::vector<double> values;
                for(int i = 0; i < polar->dataSize(); ++i)
                    values.push_back(polar->variable(iv, i));
                data[nb::str(PlanePolar::variableName(iv).c_str())] = to_numpy(values);
            }
            return data;
        }

    } // namespace

    void bind_planes(nb::module_ &m)
    {
        nb::class_<PlaneHandle>(m, "Plane", "Handle to a plane stored in the process-wide object database.")
                .def_static("from_xml", &load_plane, nb::arg("path"), nb::arg("name") = nb::none(),
                            nb::arg("thick_surfaces") = false,
                            "Read a plane with the existing XML reader and build its triangular mesh. The foils it "
                            "references must already exist.")
                .def("to_xml", &plane_to_xml, nb::arg("path"),
                     "Write the plane with the existing XML writer (as the GUI's export). Foils are referenced by name; "
                     "each foil is also saved as '<foil name>.dat' next to the XML, replacing existing files "
                     "(foil names must be plain file names). Hinges are not part of either file, use save_project to "
                     "keep them.")
                .def_prop_ro("name", [](PlaneHandle const &h)
                             { return h.get()->name(); })
                .def_prop_ro("thick_surfaces", [](PlaneHandle const &h)
                             { return h.thick_surfaces; })
                .def_prop_ro("projected_span", [](PlaneHandle const &h)
                             { return h.get()->projectedSpan(); })
                .def_prop_ro("projected_area", [](PlaneHandle const &h)
                             { return h.get()->projectedArea(); })
                .def_prop_ro("mac", [](PlaneHandle const &h)
                             { return h.get()->mac(); })
                .def_prop_ro("total_mass", [](PlaneHandle const &h)
                             { return h.get()->totalMass(); })
                .def_prop_ro("cog",
                             [](PlaneHandle const &h)
                             {
                                 Vector3d const cog = h.get()->CoG_t();
                                 return std::make_tuple(cog.x, cog.y, cog.z);
                             })
                .def_prop_ro("flap_counts", [](PlaneHandle const &h)
                             { return flap_counts(h.get()); }, "Number of trailing-edge flaps per wing.")
                .def_prop_ro("flaps", &plane_flaps, "Trailing-edge flaps in the core's order (per wing, left to right tip).")
                .def_prop_ro("wing_names", &plane_wing_names, "Wing names in build or file order.")
                .def("mesh_fuse", &mesh_fuse, nb::arg("wings"), nb::arg("n_curvature"), nb::arg("min_size"), nb::arg("max_size"), nb::arg("discard_results") = false, "Replace the fuselage mesh with a Gmsh mesh conforming to the given wings (indexes in file order). "
                                                                                                                                                                      "If the plane has results, raises RuntimeError unless discard_results=True, which deletes the "
                                                                                                                                                                      "operating points and polar data of all its polars (as the GUI does); the polar definitions stay "
                                                                                                                                                                      "and can be changed again. Releases the GIL while meshing. Returns the meshing log.")
                .def("__repr__", [](PlaneHandle const &h)
                     { return "<flow5.Plane '" + h.name + "'>"; });

        nb::class_<PlanePolarHandle>(m, "PlanePolar", "Handle to a plane polar stored in the process-wide database.")
                .def_static("from_xml", &load_plane_polar, nb::arg("path"), nb::arg("plane"), nb::arg("name") = nb::none(),
                            "Read an analysis definition with the existing XML reader and attach it to the plane "
                            "(the plane name in the file is ignored).")
                .def("to_xml", &plane_polar_to_xml, nb::arg("path"),
                     "Write the analysis definition with the existing XML writer (as the GUI's export).")
                .def_prop_ro("name", [](PlanePolarHandle const &h)
                             { return h.get()->name(); })
                .def_prop_ro("plane_name", [](PlanePolarHandle const &h)
                             { return h.get()->planeName(); })
                .def_prop_ro("type", [](PlanePolarHandle const &h)
                             { return int(h.get()->type()) + 1; }, "Polar type 1-8 (T1POLAR ... T8POLAR).")
                .def_prop_ro("flap_wing_count", [](PlanePolarHandle const &h)
                             { return h.get()->nFlapCtrls(); }, "Number of wings with flap settings; the core leaves the flaps of further wings at 0.")
                .def_prop_ro("velocity", [](PlanePolarHandle const &h)
                             { return h.get()->velocity(); })
                .def_prop_ro("thin_surfaces", [](PlanePolarHandle const &h)
                             { return h.get()->bThinSurfaces(); })
                .def_prop_rw("viscous", [](PlanePolarHandle const &h)
                             { return h.get()->isViscous(); }, [](PlanePolarHandle const &h, bool viscous)
                             { editable_polar(h)->setViscous(viscous); }, "Viscous drag from foil polars; can only be changed before the first run.")
                .def_prop_ro("size", [](PlanePolarHandle const &h)
                             { return h.get()->dataSize(); })
                .def("flap_angles", &flap_angles, nb::arg("wing"), "Flap deflections [deg] of a wing (left to right tip).")
                .def("set_flap_angles", &set_flap_angles, nb::arg("wing"), nb::arg("angles"), "Set the flap deflections [deg] of a wing, one per flap from left to right tip, + = trailing edge "
                                                                                              "down. Only before the first run.")
                .def("data", &plane_polar_data, "Polar results as a dict of 1-D numpy arrays, keyed by flow5's variable names.")
                .def("export_csv", [](PlanePolarHandle const &h)
                     { return h.get()->exportToString(", "); }, "Polar header and results in flow5's text export format.")
                .def("__repr__", [](PlanePolarHandle const &h)
                     { return "<flow5.PlanePolar '" + h.name + "' of '" + h.plane_name + "'>"; });

        m.def(
                "plane_names",
                []()
                {
                    ensure_idle();
                    std::vector<std::string> names;
                    for(int i = 0; i < Objects3d::nPlanes(); ++i)
                        names.push_back(Objects3d::planeAt(i)->name());
                    return names;
                },
                "Names of all planes in the database.");
    }

} // namespace flow5py
