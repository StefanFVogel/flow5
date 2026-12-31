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

// Python bindings for the time response of the linearized flight dynamics of a type 7 point
// (issue #8, flow5-lib/api/stabtimeresponse.h): forced response to one AVL control, response to
// initial conditions, modal response and mode animation positions (issue #5).
// The core functions read a PlaneOpp; it is rebuilt from the copied StabilityResult, so the
// results are those of the core point.

#include <array>
#include <cmath>
#include <string>
#include <tuple>
#include <vector>

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/array.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <planeopp.h>
#include <stabtimeresponse.h>

#include "session.h"
#include "stability_result.h"

namespace flow5py
{

    namespace
    {

        constexpr int STATE_SIZE = 4;
        constexpr int MODE_COUNT = 8;
        constexpr int DOF_COUNT = 6;

        using Array2d = nb::ndarray<nb::numpy, double, nb::ndim<2>>;
        using State = std::array<double, STATE_SIZE>;
        using TimeSeries = std::tuple<Array1d, Array2d>;

        /** A type 7 PlaneOpp holding the data read by the stability:: functions. */
        PlaneOpp make_opp(StabilityResult const &s)
        {
            if(s.eigenvalues.size() != MODE_COUNT || s.eigenvectors.size() != MODE_COUNT || s.a_long.size() != STATE_SIZE ||
               s.a_lat.size() != STATE_SIZE)
                throw std::invalid_argument("incomplete stability result");
            PlaneOpp opp;
            opp.setPolarType(xfl::T7POLAR);
            opp.setQInf(s.velocity);
            for(int i = 0; i < STATE_SIZE; ++i)
                for(int j = 0; j < STATE_SIZE; ++j)
                {
                    opp.m_ALong[i][j] = s.a_long[std::size_t(i)].at(std::size_t(j));
                    opp.m_ALat[i][j] = s.a_lat[std::size_t(i)].at(std::size_t(j));
                }
            for(int k = 0; k < MODE_COUNT; ++k)
            {
                opp.m_EigenValue[k] = s.eigenvalues[std::size_t(k)];
                for(int i = 0; i < STATE_SIZE; ++i)
                    opp.m_EigenVector[k][i] = s.eigenvectors[std::size_t(k)].at(std::size_t(i));
            }
            opp.m_BLong = s.b_long;
            opp.m_BLat = s.b_lat;
            return opp;
        }


        void validate_steps(double dt, int steps)
        {
            if(!(dt > 0.0) || !std::isfinite(dt))
                throw std::invalid_argument("dt must be finite and > 0 [s]");
            if(steps < 1 || steps > stability::MAXTIMESTEPS)
                throw std::invalid_argument("steps must be in [1, " + std::to_string(stability::MAXTIMESTEPS) + "]");
        }


        TimeSeries to_series(stability::TimeResponse const &response)
        {
            std::size_t const n = std::size_t(response.size());
            auto *states = new double[STATE_SIZE * n];
            for(std::size_t i = 0; i < n; ++i)
                for(std::size_t j = 0; j < STATE_SIZE; ++j)
                    states[STATE_SIZE * i + j] = response.m_State[i][j];
            nb::capsule owner(states, [](void *p) noexcept
                              { delete[] static_cast<double *>(p); });
            return {to_numpy(response.m_Time), Array2d(states, {n, std::size_t(STATE_SIZE)}, owner)};
        }


        TimeSeries forced_response(StabilityResult const &s, int control, std::vector<double> const &times,
                                   std::vector<double> const &values, double dt, int steps, bool longitudinal)
        {
            validate_steps(dt, steps);
            if(control < 0 || control >= int(s.control_names.size()))
                throw std::invalid_argument("control index out of range [0, " + std::to_string(s.control_names.size()) + ")");
            if(times.size() < 2 || times.size() != values.size())
                throw std::invalid_argument("the control history needs at least two (t, value) points");
            for(std::size_t i = 0; i < times.size(); ++i)
                if(!std::isfinite(times[i]) || !std::isfinite(values[i]) || (i > 0 && !(times[i] > times[i - 1])))
                    throw std::invalid_argument("control history times must be finite and increasing, values finite");

            stability::ControlHistory history{times, values};
            stability::TimeResponse response;
            if(!stability::forcedResponse(make_opp(s), longitudinal, control, history, dt, steps, response))
                throw std::runtime_error("the core rejected the forced response input");
            return to_series(response);
        }


        TimeSeries initial_condition_response(StabilityResult const &s, bool longitudinal, State const &y0, double dt,
                                              int steps)
        {
            validate_steps(dt, steps);
            for(double v : y0)
                if(!std::isfinite(v))
                    throw std::invalid_argument("the initial state must be finite");
            stability::TimeResponse response;
            if(!stability::initialConditionResponse(make_opp(s), longitudinal, y0, dt, steps, response))
                throw std::runtime_error("initial condition response failed (singular modal matrix?)");
            return to_series(response);
        }


        TimeSeries modal_response(StabilityResult const &s, int mode, double dt, int steps)
        {
            validate_steps(dt, steps);
            if(mode < 0 || mode >= MODE_COUNT)
                throw std::invalid_argument("mode must be in [0, 8): 0-3 longitudinal, 4-7 lateral");
            stability::TimeResponse response;
            if(!stability::modalResponse(make_opp(s), mode, dt, steps, response))
                throw std::runtime_error("modal response failed (singular modal matrix?)");
            return to_series(response);
        }


        std::array<double, DOF_COUNT> mode_position(StabilityResult const &s, int mode, double t)
        {
            if(mode < 0 || mode >= MODE_COUNT)
                throw std::invalid_argument("mode must be in [0, 8): 0-3 longitudinal, 4-7 lateral");
            if(!std::isfinite(t))
                throw std::invalid_argument("t must be finite");
            std::array<double, DOF_COUNT> dof{};
            stability::modePosition(make_opp(s), mode, t, dof);
            return dof;
        }

    } // namespace

    void bind_stability(nb::module_ &m)
    {
        m.attr("MAX_TIME_STEPS") = stability::MAXTIMESTEPS;
        m.def("forced_response", &forced_response, nb::arg("stability"), nb::arg("control"), nb::arg("times"),
              nb::arg("values"), nb::arg("dt"), nb::arg("steps"), nb::arg("longitudinal"),
              "Response to the history of one AVL control, given by at least two points (t [s], value) linearly "
              "interpolated, 0 before the first and from the last point on; RK4 with steps of dt [s]. Returns "
              "(time, state) with steps + 1 samples from t = 0, the state (u, w, q, theta) or (v, p, r, phi) in SI "
              "units and rad; stops early once a state exceeds 1e10. Prefer FlightState.forced_response.");
        m.def("initial_condition_response", &initial_condition_response, nb::arg("stability"), nb::arg("longitudinal"),
              nb::arg("y0"), nb::arg("dt"), nb::arg("steps"),
              "Free response to an initial state perturbation (analytical, steps samples at t = i*dt).");
        m.def("modal_response", &modal_response, nb::arg("stability"), nb::arg("mode"), nb::arg("dt"), nb::arg("steps"),
              "Free response starting from the eigenvector of a mode (0-3 longitudinal, 4-7 lateral).");
        m.def("mode_position", &mode_position, nb::arg("stability"), nb::arg("mode"), nb::arg("t"),
              "Position and orientation (x, y, z [m], rx, ry, rz [rad]) for the animation of a mode at time t [s].");
    }

} // namespace flow5py
