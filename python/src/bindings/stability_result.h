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

// Type 7 results copied out of a core PlaneOpp, shared by analysis.cpp (runs) and stability.cpp
// (time response). The copy holds everything the stability:: time response functions read, so a
// response can be computed after the core point has been freed.

#pragma once

#include <complex>
#include <map>
#include <string>
#include <vector>

#include <nanobind/nanobind.h>

namespace flow5py
{

    struct StabilityResult
    {
            std::map<std::string, double> derivatives;                      // dimensional and non-dimensional
            std::vector<std::map<std::string, double>> control_derivatives; // per AVL control
            std::vector<std::string> control_names;
            std::vector<std::complex<double>> eigenvalues; // 4 longitudinal, then 4 lateral modes
            std::vector<std::vector<std::complex<double>>> eigenvectors;
            std::vector<std::vector<double>> a_long, a_lat, b_long, b_lat;
            double neutral_point_x = 0.0;
            double velocity = 0.0; // trimmed speed, used by the mode animation
    };

    void bind_stability(nanobind::module_ &m);

} // namespace flow5py
