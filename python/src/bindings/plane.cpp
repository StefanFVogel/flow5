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

        PlaneHandle loadPlane(std::string const &path, std::optional<std::string> const &name, bool bThickSurfaces)
        {
            ensureIdle();
            ensureFile(path, "plane");
            std::string log;
            std::unique_ptr<PlaneXfl> pPlane(io::importPlaneFromXML(path, log));
            if(!pPlane)
                throw std::invalid_argument("cannot read a plane from " + path + ":\n" + log);
            std::string const planeName = name.value_or(pPlane->name());
            if(planeName.empty() || Objects3d::plane(planeName))
                throw std::invalid_argument(planeName.empty() ? "plane name must not be empty"
                                                              : "a plane named '" + planeName + "' already exists");
            pPlane->setName(planeName);
            ensureUniqueWingNames(pPlane.get());
            ensureFoilsExist(pPlane.get());

            return storePlane(pPlane.release(), bThickSurfaces);
        }


        // started on first use; the OpenBLAS build has no MKL threading conflict (see PlaneRun4)
        void ensureGmsh()
        {
            static std::once_flag once;
            std::call_once(once, []
                           {
        gmsh::initialize(0, nullptr, false, false);
        gmsh::option::setNumber("General.Terminal", 0);
        gmsh::option::setNumber("Geometry.OCCParallel", 1.0);
        gmsh::option::setNumber("General.NumThreads", 0); });
        }


        std::string meshFuse(PlaneHandle const &handle, std::vector<int> const &wings, int nCurvature, double minSize,
                             double maxSize, bool bDiscardResults)
        {
            PlaneXfl *pPlane = handle.get();
            if(pPlane->nFuse() == 0)
                throw std::invalid_argument("plane '" + handle.m_Name + "' has no fuselage");
            std::vector<int> sorted(wings);
            std::sort(sorted.begin(), sorted.end());
            if(std::adjacent_find(sorted.begin(), sorted.end()) != sorted.end() ||
               std::any_of(wings.begin(), wings.end(), [&](int iw)
                           { return iw < 0 || iw >= pPlane->nWings(); }))
                throw std::invalid_argument("wings must be distinct indexes in [0, " + std::to_string(pPlane->nWings()) + ")");
            if(nCurvature < 1 || nCurvature > MAX_GMSH_CURVATURE_ELEMENTS || !(minSize >= MIN_FUSE_MESH_SIZE) || !(maxSize >= minSize) ||
               !std::isfinite(maxSize))
                throw std::invalid_argument("require 1 <= n_curvature <= " + std::to_string(MAX_GMSH_CURVATURE_ELEMENTS) +
                                            " and " + std::to_string(MIN_FUSE_MESH_SIZE) + " <= min_size <= max_size [m]");
            // as the GUI (XPlane::setModPlane): results of the old geometry go, the polar definitions stay
            if(Objects3d::hasResults(pPlane))
            {
                if(!bDiscardResults)
                    throw std::runtime_error("plane '" + handle.m_Name + "' has results; pass discard_results=True to " +
                                             "delete them (as the GUI does) or build a new plane");
                Objects3d::deletePlaneResults(pPlane, false);
            }

            ensureGmsh();
            Fuse *pFuse = pPlane->fuse(0);
            pFuse->setGmshNCurvature(nCurvature);
            pFuse->setGmshMinSize(minSize);
            pFuse->setGmshMaxSize(maxSize);
            std::string log;
            {
                AnalysisGuard guard;
                nb::gil_scoped_release release;
                plane::meshFuse(pPlane, wings, handle.m_bThickSurfaces, gmesh::FRONTALDELAUNAY, log, "");
            }
            // plane::meshFuse only logs Gmsh failures
            if(pFuse->nPanel3() == 0)
                throw std::runtime_error("fuselage meshing failed:\n" + log);
            return log;
        }


        std::vector<int> flapCounts(PlaneXfl const *pPlane)
        {
            std::vector<int> counts;
            for(int iw = 0; iw < pPlane->nWings(); ++iw)
                counts.push_back(pPlane->wingAt(iw)->nFlaps());
            return counts;
        }


        template <typename Writer, typename Write>
        void writeXmlFile(std::string const &path, Write const &write)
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


        std::set<std::string> planeFoilNames(PlaneXfl const *pPlane)
        {
            std::set<std::string> names;
            for(int iw = 0; iw < pPlane->nWings(); ++iw)
                for(int is = 0; is < pPlane->wingAt(iw)->nSections(); ++is)
                    names.insert({pPlane->wingAt(iw)->leftFoilName(is), pPlane->wingAt(iw)->rightFoilName(is)});
            return names;
        }


        void ensureSafeFileName(std::string const &foil)
        {
            bool const unsafe = foil.empty() || foil == "." || foil == ".." ||
                    foil.find_first_of(std::string("/\\:\0", 4)) != std::string::npos;
            if(unsafe)
                throw std::invalid_argument("foil name '" + foil + "' cannot be used as a file name for the XML export");
        }


        /** Foils are referenced by name in the XML, so reading it back keeps the foils (and hinges) already in the
         * database; the '<foil name>.dat' files next to it make the export usable on its own. */
        void writeFoilFiles(std::filesystem::path const &directory, std::set<std::string> const &foils)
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


        void planeToXml(PlaneHandle const &handle, std::string const &path)
        {
            PlaneXfl const *pPlane = handle.get();
            std::set<std::string> const foils = planeFoilNames(pPlane);
            for(std::string const &foil : foils)
                ensureSafeFileName(foil);
            writeXmlFile<XmlPlaneWriter>(path, [&](XmlPlaneWriter &writer)
                                         { writer.writeXMLPlane(*pPlane, false); });
            writeFoilFiles(std::filesystem::absolute(path).parent_path(), foils);
        }


        void planePolarToXml(PlanePolarHandle const &handle, std::string const &path)
        {
            PlanePolar const *pPolar = handle.get();
            writeXmlFile<XmlPlanePolarWriter>(path, [&](XmlPlanePolarWriter &writer)
                                              { writer.writeXMLWPolar(pPolar); });
        }


        PlanePolarHandle loadPlanePolar(std::string const &path, PlaneHandle const &planeHandle,
                                        std::optional<std::string> const &name)
        {
            PlaneXfl const *pPlane = planeHandle.get();
            ensureFile(path, "plane polar");
            std::string log;
            std::unique_ptr<PlanePolar> pPolar(io::importAnalysisFromXML(path, log));
            if(!pPolar)
                throw std::invalid_argument("cannot read a plane polar from " + path + ":\n" + log);
            std::string const polarName = name.value_or(pPolar->name());
            if(polarName.empty() || Objects3d::wPolar(pPlane, polarName))
                throw std::invalid_argument(polarName.empty() ? "polar name must not be empty"
                                                              : "plane '" + pPlane->name() + "' already has a polar named '" +
                                                            polarName + "'");
            // the plane name in the file is ignored: the polar is attached to the given plane
            pPolar->setName(polarName);
            pPolar->setPlaneName(pPlane->name());
            pPolar->resizeFlapCtrls(pPlane); // one flap control per wing and flap of this plane
            Objects3d::insertPlanePolar(pPolar.release());
            return {pPlane->name(), polarName, g_session};
        }


        PlanePolar *editablePolar(PlanePolarHandle const &handle)
        {
            PlanePolar *pPolar = handle.get();
            if(pPolar->hasPoints())
                throw std::runtime_error("polar '" + handle.m_Name + "' already has results; load a new polar to change it");
            return pPolar;
        }


        void setFlapAngles(PlanePolarHandle const &handle, int wing, std::vector<double> const &angles)
        {
            PlanePolar *pPolar = editablePolar(handle);
            if(wing < 0 || wing >= pPolar->nFlapCtrls())
                throw std::invalid_argument("wing index out of range [0, " + std::to_string(pPolar->nFlapCtrls()) + ")");
            AngleControl &ctrl = pPolar->flapCtrls(wing);
            if(int(angles.size()) != ctrl.nValues() ||
               !std::all_of(angles.begin(), angles.end(), [](double a)
                            { return std::isfinite(a); }))
                throw std::invalid_argument("wing " + std::to_string(wing) + " has " + std::to_string(ctrl.nValues()) +
                                            " flap(s); pass one finite angle [deg] per flap");
            for(int i = 0; i < ctrl.nValues(); ++i)
                ctrl.setValue(i, angles[std::size_t(i)]);
        }


        std::vector<double> flapAngles(PlanePolarHandle const &handle, int wing)
        {
            PlanePolar const *pPolar = handle.get();
            if(wing < 0 || wing >= pPolar->nFlapCtrls())
                throw std::invalid_argument("wing index out of range [0, " + std::to_string(pPolar->nFlapCtrls()) + ")");
            std::vector<double> angles;
            for(int i = 0; i < pPolar->flapCtrls(wing).nValues(); ++i)
                angles.push_back(pPolar->flapAngleValue(wing, i));
            return angles;
        }


        using PlanePolarData = nb::typed<nb::dict, std::string, Array1d>;

        PlanePolarData planePolarData(PlanePolarHandle const &handle)
        {
            PlanePolar const *pPolar = handle.get();
            PlanePolarData data;
            for(int iv = 0; iv < PlanePolar::variableCount(); ++iv)
            {
                std::vector<double> values;
                for(int i = 0; i < pPolar->dataSize(); ++i)
                    values.push_back(pPolar->variable(iv, i));
                data[nb::str(PlanePolar::variableName(iv).c_str())] = toNumpy(values);
            }
            return data;
        }

    } // namespace


    void bindPlanes(nb::module_ &m)
    {
        nb::class_<PlaneHandle>(m, "Plane", "Handle to a plane stored in the process-wide object database.")
                .def_static("from_xml", &loadPlane, nb::arg("path"), nb::arg("name") = nb::none(),
                            nb::arg("thick_surfaces") = false,
                            "Read a plane with the existing XML reader and build its triangular mesh. The foils it "
                            "references must already exist.")
                .def("to_xml", &planeToXml, nb::arg("path"),
                     "Write the plane with the existing XML writer (as the GUI's export). Foils are referenced by name; "
                     "each foil is also saved as '<foil name>.dat' next to the XML, replacing existing files "
                     "(foil names must be plain file names). Hinges are not part of either file, use save_project to "
                     "keep them.")
                .def_prop_ro("name", [](PlaneHandle const &h)
                             { return h.get()->name(); })
                .def_prop_ro("thick_surfaces", [](PlaneHandle const &h)
                             { return h.m_bThickSurfaces; })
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
                             { return flapCounts(h.get()); }, "Number of trailing-edge flaps per wing.")
                .def_prop_ro("flaps", &planeFlaps, "Trailing-edge flaps in the core's order (per wing, left to right tip).")
                .def_prop_ro("wing_names", &planeWingNames, "Wing names in build or file order.")
                .def("mesh_fuse", &meshFuse, nb::arg("wings"), nb::arg("n_curvature"), nb::arg("min_size"), nb::arg("max_size"), nb::arg("discard_results") = false, "Replace the fuselage mesh with a Gmsh mesh conforming to the given wings (indexes in file order). "
                                                                                                                                                                     "If the plane has results, raises RuntimeError unless discard_results=True, which deletes the "
                                                                                                                                                                     "operating points and polar data of all its polars (as the GUI does); the polar definitions stay "
                                                                                                                                                                     "and can be changed again. Releases the GIL while meshing. Returns the meshing log.")
                .def("__repr__", [](PlaneHandle const &h)
                     { return "<flow5.Plane '" + h.m_Name + "'>"; });

        nb::class_<PlanePolarHandle>(m, "PlanePolar", "Handle to a plane polar stored in the process-wide database.")
                .def_static("from_xml", &loadPlanePolar, nb::arg("path"), nb::arg("plane"), nb::arg("name") = nb::none(),
                            "Read an analysis definition with the existing XML reader and attach it to the plane "
                            "(the plane name in the file is ignored).")
                .def("to_xml", &planePolarToXml, nb::arg("path"),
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
                             { return h.get()->isViscous(); }, [](PlanePolarHandle const &h, bool bViscous)
                             { editablePolar(h)->setViscous(bViscous); }, "Viscous drag from foil polars; can only be changed before the first run.")
                .def_prop_ro("size", [](PlanePolarHandle const &h)
                             { return h.get()->dataSize(); })
                .def("flap_angles", &flapAngles, nb::arg("wing"), "Flap deflections [deg] of a wing (left to right tip).")
                .def("set_flap_angles", &setFlapAngles, nb::arg("wing"), nb::arg("angles"), "Set the flap deflections [deg] of a wing, one per flap from left to right tip, + = trailing edge "
                                                                                            "down. Only before the first run.")
                .def("data", &planePolarData, "Polar results as a dict of 1-D numpy arrays, keyed by flow5's variable names.")
                .def("export_csv", [](PlanePolarHandle const &h)
                     { return h.get()->exportToString(", "); }, "Polar header and results in flow5's text export format.")
                .def("__repr__", [](PlanePolarHandle const &h)
                     { return "<flow5.PlanePolar '" + h.m_Name + "' of '" + h.m_PlaneName + "'>"; });

        m.def(
                "plane_names",
                []()
                {
                    ensureIdle();
                    std::vector<std::string> names;
                    for(int i = 0; i < Objects3d::nPlanes(); ++i)
                        names.push_back(Objects3d::planeAt(i)->name());
                    return names;
                },
                "Names of all planes in the database.");
    }

} // namespace flow5py
