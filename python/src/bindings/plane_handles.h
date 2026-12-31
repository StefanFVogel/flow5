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

// Handles to planes and plane polars, shared by the binding units (plane.cpp, geometry.cpp).
// Ownership and locking: see session.h.

#pragma once

#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

#include <objects2d.h>
#include <objects3d.h>
#include <planepolar.h>
#include <planexfl.h>
#include <wingxfl.h>

#include "session.h"

namespace flow5py
{

    struct PlaneHandle
    {
            std::string name;
            bool thick_surfaces; // mesh type built by makePlane(); the polar must match
            std::uint64_t session;

            PlaneXfl *get() const
            {
                ensure_idle();
                auto *plane = session == g_session ? dynamic_cast<PlaneXfl *>(Objects3d::plane(name)) : nullptr;
                if(!plane)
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
                if(!polar)
                    throw std::runtime_error("plane polar '" + name + "' of plane '" + plane_name +
                                             "' no longer exists (deleted or session reset)");
                return polar;
            }
    };

    /** Flap names are "<wing>_flap_<n>", so they are unique exactly when the wing names are. */
    inline void ensure_unique_wing_names(PlaneXfl const *plane)
    {
        for(int iw = 0; iw < plane->nWings(); ++iw)
            for(int jw = iw + 1; jw < plane->nWings(); ++jw)
                if(plane->wingAt(iw)->name() == plane->wingAt(jw)->name())
                    throw std::invalid_argument("plane '" + plane->name() + "' has two wings named '" +
                                                plane->wingAt(iw)->name() + "'; flap names (<wing>_flap_<n>) "
                                                                            "would be ambiguous");
    }

    inline void ensure_foils_exist(PlaneXfl const *plane)
    {
        for(int iw = 0; iw < plane->nWings(); ++iw)
        {
            WingXfl const *wing = plane->wingAt(iw);
            for(int is = 0; is < wing->nSections(); ++is)
                for(std::string const &foil : {wing->leftFoilName(is), wing->rightFoilName(is)})
                    if(!Objects2d::foilExists(foil))
                        throw std::invalid_argument("wing '" + wing->name() + "' uses foil '" + foil +
                                                    "', which is not in the database; create it first");
        }
    }

    struct FlapInfo
    {
            int wing, index;
            std::string name, side;
    };

    std::vector<FlapInfo> plane_flaps(PlaneHandle const &handle);
    std::vector<std::string> plane_wing_names(PlaneHandle const &handle);

    /** Builds the triangular mesh of a new plane and stores it in the database (takes ownership). */
    inline PlaneHandle store_plane(PlaneXfl *plane, bool thick_surfaces)
    {
        plane->makePlane(thick_surfaces, false, true); // triangular mesh, default (non-conforming) fuselage mesh
        Objects3d::insertPlane(plane);
        return {plane->name(), thick_surfaces, g_session};
    }

} // namespace flow5py
