/****************************************************************************

    flow5 application
    Copyright (C) 2025 André Deperrois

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


#pragma once

#include <array>
#include <vector>

#include <fl5lib_global.h>

class PlaneOpp;

/**
 * Time response of the linearized flight dynamics of a type 7 operating point.
 *
 * The state vectors are those of the state matrices of the PlaneOpp:
 *   - longitudinal: (u, w, q, theta)  in (m/s, m/s, rad/s, rad)
 *   - lateral:      (v, p, r, phi)    in (m/s, rad/s, rad/s, rad)
 * All values are perturbations from the steady state of the operating point, in SI units.
 *
 * The functions were moved from the GUI (StabTimeCtrls, Stab3dCtrls) without change of
 * the numerical method, so that the response can be computed without the application.
 */
namespace stability
{
    const int MAXTIMESTEPS = 1000000;      /**< upper bound on the number of time steps of a single response, to limit the memory use */
    const double DIVERGENCELIMIT = 1.e10;  /**< the value at which a response is considered divergent and the integration stops */

    /**
     * Time history of the input of one AVL-type control, defined by points (t, value).
     * The value is linearly interpolated between the points, and is 0 before the first
     * point, from the last point onwards and for negative times.
     * The time values must be in increasing order.
     */
    struct FL5LIB_EXPORT ControlHistory
    {
        std::vector<double> m_Time;   /**< the times of the points, in s */
        std::vector<double> m_Value;  /**< the control values at the points */

        double value(double time) const;
    };

    /** Sampled time response: m_Time[i] is the time of the state m_State[i]. */
    struct TimeResponse
    {
        std::vector<double> m_Time;                   /**< the sample times, in s */
        std::vector<std::array<double, 4>> m_State;   /**< the state vectors at the sample times */

        void clear()
        {
            m_Time.clear();
            m_State.clear();
        }
        int size() const {return int(m_Time.size());}
    };

    /**
     * Response to the time history of one AVL-type control, starting from the steady state.
     * RK4 integration of dy/dt = A.y + B.u(t) with nSteps time steps of length dt.
     * The response holds the initial state at t=0 and the state after each step; it stops
     * before the first state which exceeds DIVERGENCELIMIT.
     * @param bLongitudinal true for the longitudinal, false for the lateral dynamics
     * @param iAVLCtrl the index of the AVL-type control of the polar
     * @return false if the operating point is not of type 7, the control index or the input are invalid
     */
    FL5LIB_EXPORT bool forcedResponse(PlaneOpp const &pOpp, bool bLongitudinal, int iAVLCtrl,
                                      ControlHistory const &ctrl, double dt, int nSteps, TimeResponse &response);

    /**
     * Response to an initial perturbation of the state, without control input.
     * The response is evaluated analytically in the base of the eigenvectors at the times i*dt,
     * i=0..nSteps-1; it stops at the first time at which a modal coefficient exceeds DIVERGENCELIMIT.
     * @param y0 the initial state
     * @return false if the operating point is not of type 7, the input is invalid or the modal matrix is singular
     */
    FL5LIB_EXPORT bool initialConditionResponse(PlaneOpp const &pOpp, bool bLongitudinal,
                                                std::array<double, 4> const &y0, double dt, int nSteps,
                                                TimeResponse &response);

    /**
     * Response to an initial perturbation equal to the eigenvector of one mode.
     * Same method and output as initialConditionResponse().
     * @param iMode the index of the mode, 0..3 longitudinal, 4..7 lateral
     */
    FL5LIB_EXPORT bool modalResponse(PlaneOpp const &pOpp, int iMode, double dt, int nSteps, TimeResponse &response);

    /**
     * Position and orientation of the plane at time t for the free oscillation of one mode,
     * as used for the animation of the modes, obtained by analytical integration of the
     * eigenvector components. Without normalization of the amplitude.
     * @param iMode the index of the mode, 0..3 longitudinal, 4..7 lateral
     * @param dof the 6 degrees of freedom (x, y, z, rx, ry, rz) in (m, rad); all 0 if the mode is invalid
     */
    FL5LIB_EXPORT void modePosition(PlaneOpp const &pOpp, int iMode, double t, std::array<double, 6> &dof);
}
