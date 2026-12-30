/****************************************************************************

    flow5 API example - regression reference for issue #8

    Frozen copy of the time response code of the GUI before it was moved to
    flow5-lib (stability::forcedResponse, initialConditionResponse,
    modalResponse, modePosition):
      - StabTimeCtrls::getControlInput, fillCurvesForcedResponse and
        fillCurvesPerturbation (flow5-app/modules/xplane/controls/stabtimectrls.cpp)
      - Stab3dCtrls::setMode and getPosition (stab3dctrls.cpp)

    Only the widget accesses are replaced by parameters and the graph curves
    by LegacyCurve. The numerics are unchanged, so that the example can show
    that the core functions give the same result as the former GUI code.
    Do not modify, this is the reference.

*****************************************************************************/

#pragma once

#include <algorithm>
#include <cmath>
#include <complex>
#include <cstring>
#include <vector>

#include <bspline.h>
#include <constants.h>
#include <matrix.h>
#include <planeopp.h>
#include <units.h>

namespace legacy
{
    /** replaces the graph Curve: stores the points appended by the GUI code */
    struct LegacyCurve
    {
        std::vector<double> x, y;
        void appendPoint(double xp, double yp) {x.push_back(xp); y.push_back(yp);}
    };

    enum enumStabTimeResponse {MODALRESPONSE, INITIALCONDITIONS, FORCEDRESPONSE};

    inline double getControlInput(BSpline const &spline, const double &time)
    {
        if(time<0.0) return 0.0;
        if(time>=spline.lastCtrlPoint().x) return 0.0;
        for(int io=1; io<spline.outputSize(); io++)
        {
            if(spline.outputPt(io-1).x<=time && time<spline.outputPt(io).x)
            {
                double tau = (time - spline.outputPt(io-1).x)/(spline.outputPt(io).x-spline.outputPt(io-1).x);
                return spline.outputPt(io-1).y + tau * (spline.outputPt(io).y-spline.outputPt(io-1).y);
            }
        }
        return 0.0;
    }

    inline void fillCurvesForcedResponse(PlaneOpp const*pPOpp, LegacyCurve *pCurve, bool bLongitudinal, int iAVLCtrl,
                                         BSpline const &spline, double deltaT, double totalTime)
    {
        if(pPOpp->m_BLong.size()==0) return;

        double A[4][4];    memset(A, 0, 16*sizeof(double));
        double m[5][4];    memset(m, 0, 20*sizeof(double));
        double B[]{0,0,0,0};
        double y[]{0,0,0,0};
        double yp[]{0,0,0,0};

        if(!pPOpp || !pPOpp->isType7()) return;//nothing to plot

        if(bLongitudinal)
        {
            memcpy(A, pPOpp->m_ALong, 4*4*sizeof(double));
            if(pPOpp->m_BLong.size())
            {
                B[0] = pPOpp->m_BLong.at(iAVLCtrl).at(0);
                B[1] = pPOpp->m_BLong.at(iAVLCtrl).at(1);
                B[2] = pPOpp->m_BLong.at(iAVLCtrl).at(2);
                B[3] = pPOpp->m_BLong.at(iAVLCtrl).at(3);
            }
        }
        else
        {
            memcpy(A, pPOpp->m_ALat, 4*4*sizeof(double));
            if(pPOpp->m_BLat.size())
            {
                B[0] = pPOpp->m_BLat.at(iAVLCtrl).at(0);
                B[1] = pPOpp->m_BLat.at(iAVLCtrl).at(1);
                B[2] = pPOpp->m_BLat.at(iAVLCtrl).at(2);
                B[3] = pPOpp->m_BLat.at(iAVLCtrl).at(3);
            }
        }

        double m_Deltat    = deltaT;
        double m_TotalTime = totalTime;

        double  dt = m_TotalTime/1000.;
        if(dt<m_Deltat) dt = m_Deltat;

        int TotalPoints  = std::min(1000, int(m_TotalTime/dt));
        int PlotInterval = std::max(1,    int(TotalPoints/200));

        double t=0.0, ctrl_t=0.0;
        y[0] = y[1] = y[2] = y[3] = 0.0;
        pCurve[0].appendPoint(0.0, y[0]);
        pCurve[1].appendPoint(0.0, y[1]);
        pCurve[2].appendPoint(0.0, y[2]);
        pCurve[3].appendPoint(0.0, y[3]);

        // RK4
        for(int i=0; i<TotalPoints; i++)
        {
            //initial slope m1
            m[0][0] = A[0][0]*y[0] + A[0][1]*y[1] + A[0][2]*y[2] + A[0][3]*y[3];
            m[0][1] = A[1][0]*y[0] + A[1][1]*y[1] + A[1][2]*y[2] + A[1][3]*y[3];
            m[0][2] = A[2][0]*y[0] + A[2][1]*y[1] + A[2][2]*y[2] + A[2][3]*y[3];
            m[0][3] = A[3][0]*y[0] + A[3][1]*y[1] + A[3][2]*y[2] + A[3][3]*y[3];

            ctrl_t = getControlInput(spline, t);
            m[0][0] += B[0] * ctrl_t;
            m[0][1] += B[1] * ctrl_t;
            m[0][2] += B[2] * ctrl_t;
            m[0][3] += B[3] * ctrl_t;

            //middle point m2
            yp[0] = y[0] + dt/2.0 * m[0][0];
            yp[1] = y[1] + dt/2.0 * m[0][1];
            yp[2] = y[2] + dt/2.0 * m[0][2];
            yp[3] = y[3] + dt/2.0 * m[0][3];

            m[1][0] = A[0][0]*yp[0] + A[0][1]*yp[1] + A[0][2]*yp[2] + A[0][3]*yp[3];
            m[1][1] = A[1][0]*yp[0] + A[1][1]*yp[1] + A[1][2]*yp[2] + A[1][3]*yp[3];
            m[1][2] = A[2][0]*yp[0] + A[2][1]*yp[1] + A[2][2]*yp[2] + A[2][3]*yp[3];
            m[1][3] = A[3][0]*yp[0] + A[3][1]*yp[1] + A[3][2]*yp[2] + A[3][3]*yp[3];

            ctrl_t = getControlInput(spline, t+dt/2.0);
            m[1][0] += B[0] * ctrl_t;
            m[1][1] += B[1] * ctrl_t;
            m[1][2] += B[2] * ctrl_t;
            m[1][3] += B[3] * ctrl_t;

            //second point m3
            yp[0] = y[0] + dt/2.0 * m[1][0];
            yp[1] = y[1] + dt/2.0 * m[1][1];
            yp[2] = y[2] + dt/2.0 * m[1][2];
            yp[3] = y[3] + dt/2.0 * m[1][3];

            m[2][0] = A[0][0]*yp[0] + A[0][1]*yp[1] + A[0][2]*yp[2] + A[0][3]*yp[3];
            m[2][1] = A[1][0]*yp[0] + A[1][1]*yp[1] + A[1][2]*yp[2] + A[1][3]*yp[3];
            m[2][2] = A[2][0]*yp[0] + A[2][1]*yp[1] + A[2][2]*yp[2] + A[2][3]*yp[3];
            m[2][3] = A[3][0]*yp[0] + A[3][1]*yp[1] + A[3][2]*yp[2] + A[3][3]*yp[3];

            ctrl_t = getControlInput(spline, t+dt/2.0);

            m[2][0] += B[0] * ctrl_t;
            m[2][1] += B[1] * ctrl_t;
            m[2][2] += B[2] * ctrl_t;
            m[2][3] += B[3] * ctrl_t;

            //third point m4
            yp[0] = y[0] + dt * m[2][0];
            yp[1] = y[1] + dt * m[2][1];
            yp[2] = y[2] + dt * m[2][2];
            yp[3] = y[3] + dt * m[2][3];

            m[3][0] = A[0][0]*yp[0] + A[0][1]*yp[1] + A[0][2]*yp[2] + A[0][3]*yp[3];
            m[3][1] = A[1][0]*yp[0] + A[1][1]*yp[1] + A[1][2]*yp[2] + A[1][3]*yp[3];
            m[3][2] = A[2][0]*yp[0] + A[2][1]*yp[1] + A[2][2]*yp[2] + A[2][3]*yp[3];
            m[3][3] = A[3][0]*yp[0] + A[3][1]*yp[1] + A[3][2]*yp[2] + A[3][3]*yp[3];

            ctrl_t = getControlInput(spline, t+dt);

            m[3][0] += B[0] * ctrl_t;
            m[3][1] += B[1] * ctrl_t;
            m[3][2] += B[2] * ctrl_t;
            m[3][3] += B[3] * ctrl_t;

            //final slope m5
            m[4][0] = 1./6. * (m[0][0] + 2.0*m[1][0] + 2.0*m[2][0] + m[3][0]);
            m[4][1] = 1./6. * (m[0][1] + 2.0*m[1][1] + 2.0*m[2][1] + m[3][1]);
            m[4][2] = 1./6. * (m[0][2] + 2.0*m[1][2] + 2.0*m[2][2] + m[3][2]);
            m[4][3] = 1./6. * (m[0][3] + 2.0*m[1][3] + 2.0*m[2][3] + m[3][3]);

            y[0] += m[4][0] * dt;
            y[1] += m[4][1] * dt;
            y[2] += m[4][2] * dt;
            y[3] += m[4][3] * dt;
            t +=dt;
            if(fabs(y[0])>1.e10 || fabs(y[1])>1.e10 || fabs(y[2])>1.e10  || fabs(y[3])>1.e10 ) break;

            if(i%PlotInterval==0)
            {
                if(bLongitudinal)
                {
                    pCurve[0].appendPoint(t, y[0]*Units::mstoUnit());
                    pCurve[1].appendPoint(t, y[1]*Units::mstoUnit());
                    pCurve[2].appendPoint(t, y[2]*180.0/PI);//deg/s
                    pCurve[3].appendPoint(t, y[3]*180.0/PI);//deg
                }
                else
                {
                    pCurve[0].appendPoint(t, y[0]*Units::mstoUnit());
                    pCurve[1].appendPoint(t, y[1]*180.0/PI);//deg/s
                    pCurve[2].appendPoint(t, y[2]*180.0/PI);//deg/s
                    pCurve[3].appendPoint(t, y[3]*180.0/PI);//deg
                }
            }
        }
    }

    inline void fillCurvesPerturbation(PlaneOpp const*pPOpp, LegacyCurve *pCurve, bool bLongitudinal,
                                       enumStabTimeResponse m_ResponseType, int m_iCurrentMode,
                                       double const StabVar[3], double deltaT, double totalTime)
    {
        std::complex<double> M[16];// the modal matrix
        std::complex<double> InvM[16];// the inverse of the modal matrix
        std::complex<double> q[4],q0[4],y[4];//the part of each mode in the solution

        std::complex<double> in[4];
        double m_TimeInput[4];

        if(!pPOpp || !pPOpp->isType7()) return;

        double m_Deltat    = deltaT;
        double m_TotalTime = totalTime;
        double dt = m_TotalTime/1000.;
        if(dt<m_Deltat) dt = m_Deltat;

        int TotalPoints = std::min(1000, int(m_TotalTime/dt));
        //read the initial state condition
        m_TimeInput[0] = StabVar[0];
        m_TimeInput[1] = StabVar[1];
        m_TimeInput[2] = StabVar[2];
        m_TimeInput[3] = 0.0;//we start with an initial 0.0 value for pitch or bank angles

        if(m_ResponseType==INITIALCONDITIONS)
        {
            in[0] = std::complex<double>(m_TimeInput[0], 0.0);
            in[1] = std::complex<double>(m_TimeInput[1], 0.0);
            in[2] = std::complex<double>(m_TimeInput[2], 0.0);
            in[3] = std::complex<double>(m_TimeInput[3], 0.0);
        }
        else if(m_ResponseType==MODALRESPONSE)
        {
            in[0] = pPOpp->m_EigenVector[m_iCurrentMode][0];
            in[1] = pPOpp->m_EigenVector[m_iCurrentMode][1];
            in[2] = pPOpp->m_EigenVector[m_iCurrentMode][2];
            in[3] = pPOpp->m_EigenVector[m_iCurrentMode][3];
        }
        else return;

        //fill the modal matrix
        int k=0;
        if(bLongitudinal) k=0; else k=1;
        for (int i=0; i<4; i++)
        {
            for(int j=0;j<4;j++)
            {
                *(M+4*j+i) = pPOpp->m_EigenVector[k*4+i][j];
            }
        }

        //Invert the matrix
        if(!matrix::invert44(M, InvM))
        {
        }
        else
        {
            q0[0] = InvM[0] * in[0] + InvM[1] * in[1] + InvM[2] * in[2] + InvM[3] * in[3];
            q0[1] = InvM[4] * in[0] + InvM[5] * in[1] + InvM[6] * in[2] + InvM[7] * in[3];
            q0[2] = InvM[8] * in[0] + InvM[9] * in[1] + InvM[10]* in[2] + InvM[11]* in[3];
            q0[3] = InvM[12]* in[0] + InvM[13]* in[1] + InvM[14]* in[2] + InvM[15]* in[3];

            for(int i=0; i<TotalPoints; i++)
            {
                double t = i * dt;
                q[0] = q0[0] * exp(pPOpp->m_EigenValue[0+k*4]*t);
                q[1] = q0[1] * exp(pPOpp->m_EigenValue[1+k*4]*t);
                q[2] = q0[2] * exp(pPOpp->m_EigenValue[2+k*4]*t);
                q[3] = q0[3] * exp(pPOpp->m_EigenValue[3+k*4]*t);
                y[0] = *(M+4*0+0) * q[0] +*(M+4*0+1) * q[1] +*(M+4*0+2) * q[2] +*(M+4*0+3) * q[3];
                y[1] = *(M+4*1+0) * q[0] +*(M+4*1+1) * q[1] +*(M+4*1+2) * q[2] +*(M+4*1+3) * q[3];
                y[2] = *(M+4*2+0) * q[0] +*(M+4*2+1) * q[1] +*(M+4*2+2) * q[2] +*(M+4*2+3) * q[3];
                y[3] = *(M+4*3+0) * q[0] +*(M+4*3+1) * q[1] +*(M+4*3+2) * q[2] +*(M+4*3+3) * q[3];
                if(std::abs(q[0])>1.e10 || std::abs(q[1])>1.e10 || std::abs(q[2])>1.e10  || std::abs(q[3])>1.e10 ) break;

                pCurve[0].appendPoint(t, y[0].real());
                if(bLongitudinal) pCurve[1].appendPoint(t, y[1].real());
                else                           pCurve[1].appendPoint(t, y[1].real()*180.0/PI);
                pCurve[2].appendPoint(t, y[2].real()*180.0/PI);
                pCurve[3].appendPoint(t, y[3].real()*180.0/PI);
            }
        }
    }

    /** Stab3dCtrls::setMode (vabs, phi) followed by Stab3dCtrls::getPosition */
    inline void getPosition(PlaneOpp const*pPOpp, int iMode, double t, double m_ModeState[6])
    {
        double m_vabs[4], m_phi[4];
        if(!pPOpp || !pPOpp->isType7() || iMode<0)
        {
            m_vabs[0] = m_vabs[1] = m_vabs[2] = m_vabs[3] = 0.0;
            m_phi[0]  = m_phi[1]  = m_phi[2]  = m_phi[3]  = 0.0;
        }
        else
        {
            m_vabs[0] = std::abs(pPOpp->m_EigenVector[iMode][0]);
            m_vabs[1] = std::abs(pPOpp->m_EigenVector[iMode][1]);
            m_vabs[2] = std::abs(pPOpp->m_EigenVector[iMode][2]);
            m_vabs[3] = std::abs(pPOpp->m_EigenVector[iMode][3]);
            m_phi[0]  = std::arg(pPOpp->m_EigenVector[iMode][0]);
            m_phi[1]  = std::arg(pPOpp->m_EigenVector[iMode][1]);
            m_phi[2]  = std::arg(pPOpp->m_EigenVector[iMode][2]);
            m_phi[3]  = std::arg(pPOpp->m_EigenVector[iMode][3]);
        }

        if(iMode<0 || iMode>7)
        {
            memset(m_ModeState, 0, 6*sizeof(double));
            return;
        }

        double const *vabs = m_vabs;
        double const *phi  = m_phi;

        // calculate the new state
        double sigma = pPOpp->m_EigenValue[iMode].real();
        double omega = pPOpp->m_EigenValue[iMode].imag();
        double s2 = sigma*sigma;
        double o2 = omega*omega;

        if(s2+o2>PRECISION)
        {
            if(iMode<4) // longitudinal
            {
                m_ModeState[1] = 0.0;
                m_ModeState[3] = 0.0;
                m_ModeState[5] = 0.0;
                m_ModeState[0] = vabs[0]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[0])+omega*sin(omega*t+phi[0]));
                m_ModeState[2] = vabs[1]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[1])+omega*sin(omega*t+phi[1]));
                m_ModeState[4] = vabs[2]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[2])+omega*sin(omega*t+phi[2]));

                double theta_sum = vabs[3]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[3])+omega*sin(omega*t+phi[3]));
                m_ModeState[2] -= theta_sum *pPOpp->QInf();
            }
            else
            {
                m_ModeState[0] = 0.0;
                m_ModeState[2] = 0.0;
                m_ModeState[4] = 0.0;

                m_ModeState[1] = vabs[0]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[0])+omega*sin(omega*t+phi[0]));

                double psi_sum =   sigma * ( sigma * cos(omega*t+phi[2]) + omega * sin(omega*t+phi[2]))
                        + omega * (-omega * cos(omega*t+phi[2]) + sigma * sin(omega*t+phi[2]));
                psi_sum *= vabs[2] * exp(sigma*t)/(s2+o2)/(s2+o2);

                m_ModeState[1] += pPOpp->QInf() * psi_sum;

                m_ModeState[3] = vabs[3]*exp(sigma*t)*cos(omega*t+phi[3]);

                m_ModeState[5] = vabs[2]*exp(sigma*t)/(s2+o2) * (sigma*cos(omega*t+phi[2])+omega*sin(omega*t+phi[2]));
            }
        }
        else
        {
            memset(m_ModeState, 0, 6*sizeof(double));
        }
    }
}
