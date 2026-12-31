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
            std::string name;
            std::uint64_t session;

            Foil *get() const
            {
                ensure_idle();
                Foil *foil = session == g_session ? Objects2d::foil(name) : nullptr;
                if(!foil)
                    throw std::runtime_error("foil '" + name + "' no longer exists (deleted or session reset)");
                return foil;
            }
    };

    struct PolarHandle
    {
            std::string foil_name;
            std::string name;
            std::uint64_t session;

            Polar *get() const
            {
                ensure_idle();
                Polar *polar = session == g_session ? Objects2d::polar(foil_name, name) : nullptr;
                if(!polar)
                    throw std::runtime_error("polar '" + name + "' of foil '" + foil_name +
                                             "' no longer exists (deleted or session reset)");
                return polar;
            }
    };

} // namespace flow5py
