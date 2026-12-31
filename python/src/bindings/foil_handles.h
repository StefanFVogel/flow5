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

// Handles to foils and foil polars, shared by the binding units (core.cpp, project.cpp).
// Ownership and locking: see session.h.

#pragma once

#include <cstdint>
#include <stdexcept>
#include <string>

#include <foil.h>
#include <objects2d.h>
#include <polar.h>

#include "session.h"

namespace flow5py
{

    struct FoilHandle
    {
            std::string m_Name;
            std::uint64_t m_Session;

            Foil *get() const
            {
                ensureIdle();
                Foil *pFoil = m_Session == g_session ? Objects2d::foil(m_Name) : nullptr;
                if(!pFoil)
                    throw std::runtime_error("foil '" + m_Name + "' no longer exists (deleted or session reset)");
                return pFoil;
            }
    };

    struct PolarHandle
    {
            std::string m_FoilName;
            std::string m_Name;
            std::uint64_t m_Session;

            Polar *get() const
            {
                ensureIdle();
                Polar *pPolar = m_Session == g_session ? Objects2d::polar(m_FoilName, m_Name) : nullptr;
                if(!pPolar)
                    throw std::runtime_error("polar '" + m_Name + "' of foil '" + m_FoilName +
                                             "' no longer exists (deleted or session reset)");
                return pPolar;
            }
    };

} // namespace flow5py
