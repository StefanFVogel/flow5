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

// Project files (.fl5) through the core's existing reader and writer (#5, decision E7).

#include <string>
#include <vector>

#include <nanobind/nanobind.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/vector.h>

#include <flow5-io.h>
#include <objects2d.h>
#include <objects3d.h>
#include <planepolar.h>
#include <planexfl.h>

#include "foil_handles.h"
#include "plane_handles.h"
#include "session.h"

namespace nb = nanobind;
using namespace flow5py;

namespace
{

    struct ProjectContents
    {
            std::vector<FoilHandle> foils;
            std::vector<PolarHandle> polars;
            std::vector<PlaneHandle> planes;
            std::vector<PlanePolarHandle> plane_polars;
    };

    void save_project(std::string const &path)
    {
        ensure_idle();
        std::string log;
        if(!io::saveProject(path, log))
            throw std::runtime_error("saving the project to " + path + " failed:\n" + log);
    }


    ProjectContents collect_contents(bool thick_surfaces)
    {
        ProjectContents contents;
        for(int i = 0; i < Objects2d::nFoils(); ++i)
            contents.foils.push_back({Objects2d::foilAt(i)->name(), g_session});
        for(int i = 0; i < Objects2d::nPolars(); ++i)
        {
            Polar const *polar = Objects2d::polarAt(i);
            contents.polars.push_back({polar->foilName(), polar->name(), g_session});
        }
        for(int i = 0; i < Objects3d::nPlanes(); ++i)
        {
            auto *plane = dynamic_cast<PlaneXfl *>(Objects3d::planeAt(i));
            if(!plane)
                continue; // STL planes have no Python handle
            ensure_unique_wing_names(plane);
            ensure_foils_exist(plane);
            plane->makePlane(thick_surfaces, false, true);
            contents.planes.push_back({plane->name(), thick_surfaces, g_session});
        }
        for(int i = 0; i < Objects3d::nPolars(); ++i)
        {
            PlanePolar const *polar = Objects3d::planePolarAt(i);
            if(!polar->isExternalPolar() && dynamic_cast<PlaneXfl const *>(Objects3d::plane(polar->planeName())))
                contents.plane_polars.push_back({polar->planeName(), polar->name(), g_session});
        }
        return contents;
    }


    ProjectContents load_project(std::string const &path, bool thick_surfaces)
    {
        ensure_file(path, "project");
        reset_session();
        std::string log;
        try
        {
            if(!io::loadProject(path, log))
                throw std::invalid_argument("cannot read the project " + path + ":\n" + log);
            return collect_contents(thick_surfaces);
        }
        catch(...)
        {
            reset_session(); // no half-loaded database
            throw;
        }
    }

} // namespace

void flow5py::bind_project(nb::module_ &m)
{
    nb::class_<ProjectContents>(m, "ProjectContents", "Handles to the objects of a loaded project.")
            .def_ro("foils", &ProjectContents::foils)
            .def_ro("polars", &ProjectContents::polars)
            .def_ro("planes", &ProjectContents::planes, "Planes built from wings (STL planes are skipped).")
            .def_ro("plane_polars", &ProjectContents::plane_polars, "Polars of these planes (external polars skipped).");

    m.def("save_project", &save_project, nb::arg("path"),
          "Save all objects (foils with hinges, polars, planes, plane polars with flap settings and results) "
          "to a flow5 project file (.fl5), as the GUI does. The core writer reports only a file that cannot be "
          "opened, not later write errors.");
    m.def("load_project", &load_project, nb::arg("path"), nb::arg("thick_surfaces") = false,
          "Replace the database by the objects of a .fl5 project (like reset(): existing handles become "
          "invalid). All planes are meshed with thin or thick surfaces as with Plane.from_xml, so only the "
          "polars of that mesh type run. A failed load leaves an empty database; the core reader does not "
          "detect every truncated file.");
}
