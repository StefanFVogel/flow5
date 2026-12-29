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


#include <cmath>
#include <complex>

#include <stabtimeresponse.h>

#include <constants.h>
#include <matrix.h>
#include <planeopp.h>


namespace
{
    bool isValidTimeStep(double dt, int nSteps)
    {
        return std::isfinite(dt) && dt>0.0 && nSteps>=0 && nSteps<=stability::MAXTIMESTEPS;
    }

    /** dy/dt = A.y + B.u */
    void slope(double const A[4][4], double const B[4], double const y[4], double u, double m[4])
    {
        for(int i=0; i<4; i++)
        {
            m[i] = A[i][0]*y[0] + A[i][1]*y[1] + A[i][2]*y[2] + A[i][3]*y[3];
            m[i] += B[i] * u;
        }
    }

    /**
     * Free response from the initial state in, evaluated in the base of the eigenvectors.
     * @param k 0 for the longitudinal, 1 for the lateral modes
     */
    bool perturbationResponse(PlaneOpp const &pOpp, int k, std::complex<double> const in[4],
                              double dt, int nSteps, stability::TimeResponse &response)
    {
        std::complex<double> M[16];    // the modal matrix
        std::complex<double> InvM[16]; // the inverse of the modal matrix
        std::complex<double> q[4], q0[4], y[4]; // the part of each mode in the solution

        // fill the modal matrix
        for (int i=0; i<4; i++)
        {
            for(int j=0; j<4; j++)
            {
                *(M+4*j+i) = pOpp.m_EigenVector[k*4+i][j];
            }
        }

        if(!matrix::invert44(M, InvM)) return false;

        // calculate the modal coefficients at t=0
        q0[0] = InvM[0] * in[0] + InvM[1] * in[1] + InvM[2] * in[2] + InvM[3] * in[3];
        q0[1] = InvM[4] * in[0] + InvM[5] * in[1] + InvM[6] * in[2] + InvM[7] * in[3];
        q0[2] = InvM[8] * in[0] + InvM[9] * in[1] + InvM[10]* in[2] + InvM[11]* in[3];
        q0[3] = InvM[12]* in[0] + InvM[13]* in[1] + InvM[14]* in[2] + InvM[15]* in[3];

        response.m_Time.reserve(nSteps);
        response.m_State.reserve(nSteps);
        for(int i=0; i<nSteps; i++)
        {
            double t = i * dt;
            for(int j=0; j<4; j++) q[j] = q0[j] * exp(pOpp.m_EigenValue[j+k*4]*t);
            for(int j=0; j<4; j++) y[j] = *(M+4*j+0) * q[0] + *(M+4*j+1) * q[1] + *(M+4*j+2) * q[2] + *(M+4*j+3) * q[3];
            if(std::abs(q[0])>stability::DIVERGENCELIMIT || std::abs(q[1])>stability::DIVERGENCELIMIT ||
               std::abs(q[2])>stability::DIVERGENCELIMIT || std::abs(q[3])>stability::DIVERGENCELIMIT) break;

            response.m_Time.push_back(t);
            response.m_State.push_back({y[0].real(), y[1].real(), y[2].real(), y[3].real()});
        }
        return true;
    }
}


double stability::ControlHistory::value(double time) const
{
    if(time<0.0) return 0.0;
    if(m_Time.size()<2 || m_Time.size()!=m_Value.size()) return 0.0;
    if(time>=m_Time.back()) return 0.0;
    // linear search on purpose: same result as the former GUI code also for unsorted points
    for(size_t io=1; io<m_Time.size(); io++)
    {
        if(m_Time[io-1]<=time && time<m_Time[io])
        {
            double tau = (time - m_Time[io-1])/(m_Time[io]-m_Time[io-1]);
            return m_Value[io-1] + tau * (m_Value[io]-m_Value[io-1]);
        }
    }
    return 0.0;
}


bool stability::forcedResponse(PlaneOpp const &pOpp, bool bLongitudinal, int iAVLCtrl, ControlHistory const &ctrl,
                               double dt, int nSteps, TimeResponse &response)
{
    // Builds the forced response from the state matrix and the forced input matrix
    // using a RK4 integration scheme.
    response.clear();
    if(!pOpp.isType7() || !isValidTimeStep(dt, nSteps)) return false;
    if(ctrl.m_Time.size()!=ctrl.m_Value.size()) return false;

    std::vector<std::vector<double>> const &BCtrl = bLongitudinal ? pOpp.m_BLong : pOpp.m_BLat;
    if(iAVLCtrl<0 || iAVLCtrl>=int(BCtrl.size()) || BCtrl.at(iAVLCtrl).size()<4) return false;

    double const (&A)[4][4] = bLongitudinal ? pOpp.m_ALong : pOpp.m_ALat;
    double const B[]{BCtrl.at(iAVLCtrl).at(0), BCtrl.at(iAVLCtrl).at(1), BCtrl.at(iAVLCtrl).at(2), BCtrl.at(iAVLCtrl).at(3)};
    double m[5][4];
    double y[]{0,0,0,0};
    double yp[]{0,0,0,0};

    response.m_Time.reserve(nSteps+1);
    response.m_State.reserve(nSteps+1);

    // forced response from the initial steady state: initial conditions are 0
    double t=0.0;
    response.m_Time.push_back(t);
    response.m_State.push_back({y[0], y[1], y[2], y[3]});

    for(int i=0; i<nSteps; i++)
    {
        // initial slope m1
        slope(A, B, y, ctrl.value(t), m[0]);

        // middle point m2
        for(int j=0; j<4; j++) yp[j] = y[j] + dt/2.0 * m[0][j];
        slope(A, B, yp, ctrl.value(t+dt/2.0), m[1]);

        // second middle point m3
        for(int j=0; j<4; j++) yp[j] = y[j] + dt/2.0 * m[1][j];
        slope(A, B, yp, ctrl.value(t+dt/2.0), m[2]);

        // end point m4
        for(int j=0; j<4; j++) yp[j] = y[j] + dt * m[2][j];
        slope(A, B, yp, ctrl.value(t+dt), m[3]);

        // final slope m5
        for(int j=0; j<4; j++) m[4][j] = 1./6. * (m[0][j] + 2.0*m[1][j] + 2.0*m[2][j] + m[3][j]);

        for(int j=0; j<4; j++) y[j] += m[4][j] * dt;
        t += dt;
        if(fabs(y[0])>DIVERGENCELIMIT || fabs(y[1])>DIVERGENCELIMIT || fabs(y[2])>DIVERGENCELIMIT || fabs(y[3])>DIVERGENCELIMIT) break;

        response.m_Time.push_back(t);
        response.m_State.push_back({y[0], y[1], y[2], y[3]});
    }
    return true;
}


bool stability::initialConditionResponse(PlaneOpp const &pOpp, bool bLongitudinal, std::array<double, 4> const &y0,
                                         double dt, int nSteps, TimeResponse &response)
{
    response.clear();
    if(!pOpp.isType7() || !isValidTimeStep(dt, nSteps)) return false;

    std::complex<double> const in[]{{y0[0], 0.0}, {y0[1], 0.0}, {y0[2], 0.0}, {y0[3], 0.0}};
    return perturbationResponse(pOpp, bLongitudinal ? 0 : 1, in, dt, nSteps, response);
}


bool stability::modalResponse(PlaneOpp const &pOpp, int iMode, double dt, int nSteps, TimeResponse &response)
{
    response.clear();
    if(!pOpp.isType7() || !isValidTimeStep(dt, nSteps) || iMode<0 || iMode>7) return false;

    // start with the initial conditions which will excite only the requested mode
    std::complex<double> const *in = pOpp.m_EigenVector[iMode];
    return perturbationResponse(pOpp, iMode<4 ? 0 : 1, in, dt, nSteps, response);
}


void stability::modePosition(PlaneOpp const &pOpp, int iMode, double t, std::array<double, 6> &dof)
{
    dof.fill(0.0);
    if(!pOpp.isType7() || iMode<0 || iMode>7) return;

    double vabs[4], phi[4];
    for(int i=0; i<4; i++)
    {
        vabs[i] = std::abs(pOpp.m_EigenVector[iMode][i]);
        phi[i]  = std::arg(pOpp.m_EigenVector[iMode][i]);
    }

    // calculate the new state
    double sigma = pOpp.m_EigenValue[iMode].real();
    double omega = pOpp.m_EigenValue[iMode].imag();
    double s2 = sigma*sigma;
    double o2 = omega*omega;

    if(s2+o2<=PRECISION) return; // something went wrong somewhere

    if(iMode<4) // longitudinal
    {
        //x, z, theta are evaluated by direct integration of u, w, q
        dof[0] = vabs[0]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[0])+omega*sin(omega*t+phi[0]));
        dof[2] = vabs[1]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[1])+omega*sin(omega*t+phi[1]));
        dof[4] = vabs[2]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[2])+omega*sin(omega*t+phi[2]));

        //add u0 x theta_sum to z component
        double theta_sum = vabs[3]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[3])+omega*sin(omega*t+phi[3]));
        dof[2] -= theta_sum *pOpp.QInf();
    }
    else
    {
        // y, phi, psi evaluation
        // integrate (v+u0.psi.cos(theta0)) to get y
        dof[1] = vabs[0]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[0])+omega*sin(omega*t+phi[0]));

        //integrate psi = integrate twice r (thanks Matlab !)
        double psi_sum =   sigma * ( sigma * cos(omega*t+phi[2]) + omega * sin(omega*t+phi[2]))
                         + omega * (-omega * cos(omega*t+phi[2]) + sigma * sin(omega*t+phi[2]));
        psi_sum *= vabs[2] * exp(sigma*t)/(s2+o2)/(s2+o2);

        dof[1] += pOpp.QInf() * psi_sum;

        // get directly phi from fourth eigenvector component (alternatively integrate p+r.tan(theta0));
        dof[3] = vabs[3]*exp(sigma*t)*cos(omega*t+phi[3]);

        // integrate once 'p+r.sin(theta0)' to get heading angle
        dof[5] = vabs[2]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[2])+omega*sin(omega*t+phi[2]));
    }
}
