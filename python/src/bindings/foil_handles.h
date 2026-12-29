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
        if (!foil)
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
        if (!polar)
            throw std::runtime_error("polar '" + name + "' of foil '" + foil_name +
                                     "' no longer exists (deleted or session reset)");
        return polar;
    }
};

} // namespace flow5py
