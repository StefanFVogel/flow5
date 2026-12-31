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

// Session state shared by all binding units.
//
// Ownership model: every core object lives in the process-wide object databases
// (Objects2d, Objects3d). Python handles never own core objects; they store the
// object's name(s) plus the session generation and resolve the pointer on each
// access. reset() deletes all objects and starts a new generation, so stale
// handles raise instead of dangling. While an analysis runs (GIL released), the
// databases are locked for all other threads.

#pragma once

#include <atomic>
#include <cstdint>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <vector>

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>

namespace flow5py
{

    namespace nb = nanobind;

    inline std::uint64_t g_session = 0;
    inline std::atomic<bool> g_analysisRunning{false};

    using Array1d = nb::ndarray<nb::numpy, double, nb::ndim<1>>;

    inline void ensureIdle()
    {
        if(g_analysisRunning.load())
            throw std::runtime_error("an analysis is running; the object database is locked until it finishes");
    }

    inline void ensureFile(std::string const &path, char const *what)
    {
        if(!std::filesystem::is_regular_file(path))
            throw std::invalid_argument(std::string(what) + " file not found: " + path);
    }

    inline Array1d toNumpy(std::vector<double> const &values)
    {
        auto *pCopy = new std::vector<double>(values);
        nb::capsule owner(pCopy, [](void *p) noexcept
                          { delete static_cast<std::vector<double> *>(p); });
        return Array1d(pCopy->data(), {pCopy->size()}, owner);
    }

    /** Marks an analysis as running; the GIL may be released while it lives. */
    struct AnalysisGuard
    {
            AnalysisGuard()
            {
                if(g_analysisRunning.exchange(true))
                    throw std::runtime_error("another analysis is already running in this process");
            }
            ~AnalysisGuard() { g_analysisRunning.store(false); }
            AnalysisGuard(AnalysisGuard const &) = delete;
            AnalysisGuard &operator=(AnalysisGuard const &) = delete;
    };

    void bindPlanes(nb::module_ &m);
    void bindGeometry(nb::module_ &m);
    void bindAnalysis(nb::module_ &m);
    void bindProject(nb::module_ &m);

    /** Delete all objects (globals::deleteObjects) and start a new session generation. */
    void resetSession();

} // namespace flow5py
