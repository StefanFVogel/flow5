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
            std::string m_Name;
            bool m_bThickSurfaces; // mesh type built by makePlane(); the polar must match
            std::uint64_t m_Session;

            PlaneXfl *get() const
            {
                ensureIdle();
                auto *pPlane = m_Session == g_session ? dynamic_cast<PlaneXfl *>(Objects3d::plane(m_Name)) : nullptr;
                if(!pPlane)
                    throw std::runtime_error("plane '" + m_Name + "' no longer exists (deleted or session reset)");
                return pPlane;
            }
    };

    struct PlanePolarHandle
    {
            std::string m_PlaneName;
            std::string m_Name;
            std::uint64_t m_Session;

            PlanePolar *get() const
            {
                ensureIdle();
                Plane const *pPlane = m_Session == g_session ? Objects3d::plane(m_PlaneName) : nullptr;
                PlanePolar *pPolar = pPlane ? Objects3d::wPolar(pPlane, m_Name) : nullptr;
                if(!pPolar)
                    throw std::runtime_error("plane polar '" + m_Name + "' of plane '" + m_PlaneName +
                                             "' no longer exists (deleted or session reset)");
                return pPolar;
            }
    };

    /** Flap names are "<wing>_flap_<n>", so they are unique exactly when the wing names are. */
    inline void ensureUniqueWingNames(PlaneXfl const *pPlane)
    {
        for(int iw = 0; iw < pPlane->nWings(); ++iw)
            for(int jw = iw + 1; jw < pPlane->nWings(); ++jw)
                if(pPlane->wingAt(iw)->name() == pPlane->wingAt(jw)->name())
                    throw std::invalid_argument("plane '" + pPlane->name() + "' has two wings named '" +
                                                pPlane->wingAt(iw)->name() + "'; flap names (<wing>_flap_<n>) "
                                                                             "would be ambiguous");
    }

    inline void ensureFoilsExist(PlaneXfl const *pPlane)
    {
        for(int iw = 0; iw < pPlane->nWings(); ++iw)
        {
            WingXfl const *pWing = pPlane->wingAt(iw);
            for(int is = 0; is < pWing->nSections(); ++is)
                for(std::string const &foil : {pWing->leftFoilName(is), pWing->rightFoilName(is)})
                    if(!Objects2d::foilExists(foil))
                        throw std::invalid_argument("wing '" + pWing->name() + "' uses foil '" + foil +
                                                    "', which is not in the database; create it first");
        }
    }

    struct FlapInfo
    {
            int wing, index;
            std::string name, side;
    };

    std::vector<FlapInfo> planeFlaps(PlaneHandle const &handle);
    std::vector<std::string> planeWingNames(PlaneHandle const &handle);

    /** Builds the triangular mesh of a new plane and stores it in the database (takes ownership). */
    inline PlaneHandle storePlane(PlaneXfl *pPlane, bool bThickSurfaces)
    {
        pPlane->makePlane(bThickSurfaces, false, true); // triangular mesh, default (non-conforming) fuselage mesh
        Objects3d::insertPlane(pPlane);
        return {pPlane->name(), bThickSurfaces, g_session};
    }

} // namespace flow5py
