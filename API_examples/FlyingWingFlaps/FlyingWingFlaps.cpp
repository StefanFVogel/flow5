/****************************************************************************

    flow5 API example: flying wing with elevons (issue #3)

    Reference case and regression test for flap (control surface) automation:
      1. builds a swept flying wing whose outer panels carry trailing-edge
         flaps (elevons); the hinge line is defined on the foil
      2. type 1 polars: symmetric elevon sweep -10°...+10°, alpha sweep each
         -> CL, Cm, hinge moments as a function of the elevon angle
      3. type 7 polar: elevon angle as control variable -> trimmed alpha
         (Cm = 0) and trim speed for each elevon angle, plus control
         derivatives for an elevator and an aileron mix (AVL controls)
      4. time response of a trimmed type 7 condition (issue #8): elevon
         pulse, initial conditions, modes; the core functions in flow5-lib
         are compared with a frozen copy of the former GUI code
         (legacytimeresponse.h)
      5. writes the type 7 polar with the existing XML writer, reads it
         back and compares the flap settings and AVL gains
      6. checks the physical plausibility of the results; the exit code is
         0 if all checks pass, 1 otherwise

    Conventions verified in the flow5-lib sources (see docs/flaps.md):
      - flaps are numbered per wing from the left tip to the right tip
      - flap angle > 0 is trailing edge down
      - a wing panel (Surface) carries a flap only if the foils at both of
        its ends have a TE flap; LE flaps are not used in 3D analyses

*****************************************************************************/

#include <array>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <format>
#include <iostream>
#include <string>
#include <vector>

#include <QFile>

#include <api.h>
#include <bspline.h>
#include <flow5-io.h>
#include <foil.h>
#include <objects2d.h>
#include <objects3d.h>
#include <panelanalysis.h>
#include <planeopp.h>
#include <planepolar.h>
#include <planepolarnamemaker.h>
#include <planetask.h>
#include <planexfl.h>
#include <stabtimeresponse.h>
#include <units.h>
#include <wingopp.h>
#include <wingxfl.h>
#include <xmlplanepolarwriter.h>
#include <xmlplanewriter.h>

#include "legacytimeresponse.h"

namespace
{
    // --- geometry [m, °] --------------------------------------------------
    constexpr int    NACA_DIGITS      = 10;    // NACA 0010: Cm0 > 0 from sweep + washout
    constexpr int    FOIL_POINTS      = 200;
    constexpr int    FOIL_PANELS      = 150;
    constexpr double FOIL_BUNCHING    = 0.7;
    constexpr double HINGE_X          = 0.75;  // hinge at 75 % chord
    constexpr double HINGE_Y          = 0.5;   // mid-thickness (2D only)

    constexpr double ROOT_CHORD       = 0.30;
    constexpr double KINK_Y           = 0.40;  // start of the elevon
    constexpr double KINK_CHORD       = 0.24;
    constexpr double KINK_OFFSET      = 0.18;
    constexpr double KINK_TWIST       = -1.0;
    constexpr double TIP_Y            = 1.00;
    constexpr double TIP_CHORD        = 0.15;
    constexpr double TIP_OFFSET       = 0.45;  // ~24° leading edge sweep
    constexpr double TIP_TWIST        = -4.0;  // washout
    constexpr int    NX_PANELS        = 12;
    constexpr int    NY_INNER         = 7;
    constexpr int    NY_OUTER         = 13;

    // --- mass [kg, m] -----------------------------------------------------
    constexpr double STRUCT_MASS      = 0.40;
    constexpr double PAYLOAD_MASS     = 0.45;
    constexpr double PAYLOAD_X        = 0.21;  // -> static margin ~9 % MAC

    // --- analyses -----------------------------------------------------------
    constexpr double VELOCITY         = 15.0;  // m/s, type 1 polars
    constexpr int    MAX_THREADS      = 16;
    const std::vector<double> ELEVON_ANGLES = {-10.0, -5.0, 0.0, 5.0, 10.0};
    const std::vector<double> ALPHAS        = {-2.0, 0.0, 2.0, 4.0, 6.0, 8.0};
    // trimmed flight needs reflex (TE up); for delta > 0 the Cm = 0 solution has no
    // positive lift, below -6° the trimmed alpha exceeds ~13° (beyond an inviscid model)
    const std::vector<double> TRIM_ANGLES   = {-6.0, -5.0, -4.0, -3.0, -2.0, -1.0, 0.0};
    constexpr double ALPHA_REF        = 4.0;   // alpha used for the flap derivatives

    // --- time response (issue #8) -------------------------------------------
    constexpr double TIME_TRIM_ANGLE  = -3.0;  // trimmed condition of the T7 sweep used for the response
    // control history: B-spline control points (t [s], control value = elevon angle [°])
    const std::vector<std::array<double, 2>> ELEVON_PULSE = {{0.0, 0.0}, {0.2, 1.0}, {0.8, 1.0}, {1.0, 0.0}};
    // {deltaT [s], total time [s]} as entered in the GUI; the first one is the GUI default
    const std::vector<std::array<double, 2>> TIME_SETTINGS = {{0.001, 1.0}, {0.01, 10.0}};
    constexpr double INITIAL_U        = 1.0;   // initial perturbation u (or v) [m/s]
    constexpr double INITIAL_W        = 0.5;   // initial perturbation w [m/s] (or p [rad/s])
    constexpr double INITIAL_Q        = 0.1;   // initial perturbation q (or r) [rad/s]
    constexpr int    MODE_TIME_STEPS  = 200;   // mode animation: number of time samples
    constexpr double MODE_TIME_STEP   = 0.05;  // mode animation: time step [s]

    // --- plausibility bounds ----------------------------------------------
    constexpr double TOL_SYM          = 1.0e-6; // relative symmetry tolerance
    constexpr double TOL_XML          = 1.0e-3; // XML writes flap angles with 3 decimals
    constexpr double TOL_CROSS        = 1.0e-3; // max. cross-coupling ratio of the pitch/roll mixes
    constexpr double TAU_MIN          = 0.3;    // flap effectiveness band for cf/c = 0.25
    constexpr double TAU_MAX          = 0.8;

    int g_nFailed = 0;

    void check(bool bOK, std::string const &what)
    {
        std::cout << (bOK ? "  [PASS] " : "  [FAIL] ") << what << std::endl;
        if(!bOK) g_nFailed++;
    }

    Foil *makeFoil(std::string const &name, bool bTEFlap)
    {
        Foil *pFoil = new Foil;
        if(!Objects2d::makeNacaFoil(pFoil, NACA_DIGITS, FOIL_POINTS))
        {
            delete pFoil;
            return nullptr;
        }
        pFoil->setName(name);
        pFoil->rePanel(FOIL_PANELS, FOIL_BUNCHING);
        // the flap angle stays 0 on the foil: since v7.50 the angle belongs to the polar
        if(bTEFlap) pFoil->setTEFlapData(true, HINGE_X, HINGE_Y, 0.0);
        Objects2d::insertThisFoil(pFoil);
        return pFoil;
    }

    PlaneXfl *makeFlyingWing(Foil const *pRootFoil, Foil const *pElevonFoil)
    {
        PlaneXfl *pPlane = new PlaneXfl;
        pPlane->setName("Flying wing elevons");
        Objects3d::insertPlane(pPlane);

        WingXfl *pWing = pPlane->addWing();
        pWing->setName("Main wing");
        pWing->makeDefaultWing();
        pWing->insertSection(1);
        pPlane->setWingPosition(pWing, {0.0, 0.0, 0.0});

        // the kink section uses the flapped foil: the inner panel (root..kink)
        // has a flap only at one end and therefore carries no flap
        std::string const foils[] = {pRootFoil->name(), pElevonFoil->name(), pElevonFoil->name()};
        double const ypos[]   = {0.0,        KINK_Y,      TIP_Y};
        double const chord[]  = {ROOT_CHORD, KINK_CHORD,  TIP_CHORD};
        double const offset[] = {0.0,        KINK_OFFSET, TIP_OFFSET};
        double const twist[]  = {0.0,        KINK_TWIST,  TIP_TWIST};
        int const ny[]        = {NY_INNER,   NY_OUTER,    NY_OUTER};
        for(int is=0; is<pWing->nSections(); is++)
        {
            WingSection &sec = pWing->section(is);
            sec.setLeftFoilName(foils[is]);
            sec.setRightFoilName(foils[is]);
            sec.setYPosition(ypos[is]);
            sec.setChord(chord[is]);
            sec.setXOffset(offset[is]);
            sec.setTwist(twist[is]);
            sec.setDihedral(0.0);
            sec.setNX(NX_PANELS);
            sec.setNY(ny[is]);
            sec.setXDistType(xfl::TANH);
            sec.setYDistType(xfl::UNIFORM);
        }

        pWing->inertia().setStructuralMass(STRUCT_MASS);
        pPlane->inertia().appendPointMass(PAYLOAD_MASS, {PAYLOAD_X, 0.0, 0.0}, "Payload");

        pPlane->makePlane(false, false, true); // thin surfaces, triangular mesh
        return pPlane;
    }

    PlanePolar *makePolar(PlaneXfl const *pPlane, xfl::enumPolarType type)
    {
        PlanePolar *pPolar = new PlanePolar;
        pPolar->setPlaneName(pPlane->name());
        pPolar->setType(type);
        pPolar->setAnalysisMethod(xfl::TRIUNIFORM);
        pPolar->setReferenceDim(xfl::PROJECTED);
        pPolar->setReferenceArea(pPlane->projectedArea());
        pPolar->setReferenceSpanLength(pPlane->projectedSpan());
        pPolar->setReferenceChordLength(pPlane->mac());
        pPolar->setThinSurfaces(true);
        pPolar->setViscous(false); // CL, Cm and hinge moments are inviscid results
        pPolar->setVelocity(VELOCITY);
        pPolar->setAutoInertia(true);
        pPolar->retrieveInertia(pPlane);
        pPolar->resizeFlapCtrls(pPlane);
        return pPolar;
    }

    void insertPolar(PlaneXfl const *pPlane, PlanePolar *pPolar, std::string const &suffix)
    {
        pPolar->setName(PlanePolarNameMaker::makeName(pPlane, pPolar) + suffix);
        Objects3d::insertPlPolar(pPolar);
    }

    std::vector<PlaneOpp*> runTask(PlaneXfl *pPlane, PlanePolar *pPolar, std::vector<double> const &opps)
    {
        PlaneTask task;
        task.outputToStdIO(false);
        task.setKeepOpps(true);
        task.setObjects(pPlane, pPolar);
        task.setComputeDerivatives(false);
        if(pPolar->isType7()) task.setStabOppList(opps);
        else                  task.setOppList(opps);
        task.run();
        return task.planeOppList();
    }

    PlaneOpp const *oppAt(std::vector<PlaneOpp*> const &opps, double alpha)
    {
        for(PlaneOpp const *pPOpp : opps)
            if(std::fabs(pPOpp->alpha()-alpha)<ANGLEPRECISION) return pPOpp;
        return nullptr;
    }

    bool isStrictlyMonotonic(std::vector<double> const &v, bool bIncreasing)
    {
        for(size_t i=1; i<v.size(); i++)
            if(bIncreasing ? v[i]<=v[i-1] : v[i]>=v[i-1]) return false;
        return v.size()>1;
    }

    bool nearlyEqual(double a, double b, double reltol)
    {
        return std::fabs(a-b) <= reltol*std::max({1.0, std::fabs(a), std::fabs(b)});
    }

    /** curves of the forced response as filled by StabTimeCtrls::fillCurvesForcedResponse */
    std::array<legacy::LegacyCurve, 4> forcedCurves(stability::TimeResponse const &resp, bool bLong, int plotInterval)
    {
        std::array<legacy::LegacyCurve, 4> c;
        for(int j=0; j<4; j++) c[j].appendPoint(0.0, resp.m_State[0][j]);
        for(int i=0; i<resp.size()-1; i++)
        {
            if(i%plotInterval!=0) continue;
            double t = resp.m_Time[i+1];
            std::array<double, 4> const &y = resp.m_State[i+1];
            c[0].appendPoint(t, y[0]*Units::mstoUnit());
            c[1].appendPoint(t, bLong ? y[1]*Units::mstoUnit() : y[1]*180.0/PI);
            c[2].appendPoint(t, y[2]*180.0/PI);
            c[3].appendPoint(t, y[3]*180.0/PI);
        }
        return c;
    }

    /** curves of the initial condition and modal responses as filled by StabTimeCtrls::fillCurvesPerturbation */
    std::array<legacy::LegacyCurve, 4> perturbationCurves(stability::TimeResponse const &resp, bool bLong)
    {
        std::array<legacy::LegacyCurve, 4> c;
        for(int i=0; i<resp.size(); i++)
        {
            double t = resp.m_Time[i];
            std::array<double, 4> const &y = resp.m_State[i];
            c[0].appendPoint(t, y[0]);
            c[1].appendPoint(t, bLong ? y[1] : y[1]*180.0/PI);
            c[2].appendPoint(t, y[2]*180.0/PI);
            c[3].appendPoint(t, y[3]*180.0/PI);
        }
        return c;
    }

    /** max. absolute deviation of the curve points; infinite if the curves differ in size, are empty or hold NaN */
    double maxDeviation(legacy::LegacyCurve const ref[4], std::array<legacy::LegacyCurve, 4> const &cur)
    {
        double dev = 0.0;
        for(int j=0; j<4; j++)
        {
            if(ref[j].x.empty() || ref[j].x.size()!=cur[j].x.size()) return INFINITY;
            for(size_t i=0; i<ref[j].x.size(); i++)
            {
                double dx = std::fabs(ref[j].x[i]-cur[j].x[i]), dy = std::fabs(ref[j].y[i]-cur[j].y[i]);
                if(std::isnan(dx) || std::isnan(dy)) return INFINITY;
                dev = std::max({dev, dx, dy});
            }
        }
        return dev;
    }

    /** symmetric elevon deflection: same angle on all flaps of wing 0 */
    void setSymmetricElevons(PlanePolar *pPolar, double value)
    {
        AngleControl &ctrl = pPolar->flapCtrls(0);
        for(int i=0; i<ctrl.nValues(); i++) ctrl.setValue(i, value);
    }
}


int main()
{
    // SI units for all input and output
    Units::setLengthUnit(Units::M);
    Units::setMassUnit(Units::KG);
    globals::updateUnits();
    PanelAnalysis::setMaxThreadCount(MAX_THREADS);

    std::cout << "flow5 API example: flying wing with elevons\n\n";

    Foil *pRootFoil   = makeFoil(std::format("NACA {:04d}", NACA_DIGITS), false);
    Foil *pElevonFoil = makeFoil(std::format("NACA {:04d} elevon", NACA_DIGITS), true);
    if(!pRootFoil || !pElevonFoil)
    {
        std::cerr << "Error making the foils" << std::endl;
        globals::deleteObjects();
        return 1;
    }

    PlaneXfl *pPlane = makeFlyingWing(pRootFoil, pElevonFoil);
    WingXfl const *pWing = pPlane->wingAt(0);

    std::cout << std::format("Geometry: span={:.3f} m  area={:.4f} m2  MAC={:.4f} m  mass={:.3f} kg  CoG.x={:.4f} m\n",
                             pPlane->projectedSpan(), pPlane->projectedArea(), pPlane->mac(),
                             pPlane->totalMass(), pPlane->CoG_t().x);
    std::cout << std::format("Flaps on main wing: {:d} ({:s} ... {:s})\n\n", pWing->nFlaps(),
                             pPlane->flapName(0), pPlane->flapName(pWing->nFlaps()-1));

    std::cout << "Checks: geometry\n";
    check(pWing->nFlaps()==2, "two elevons: only the outer panels have flapped foils at both ends");

    // ------------------------------------------------------------------------
    // 1. Type 1 polars: symmetric elevon sweep
    // ------------------------------------------------------------------------
    std::cout << "\nType 1 polars, V=" << VELOCITY << " m/s, symmetric elevon sweep\n";
    std::cout << "  delta[°]  alpha[°]        CL          Cm    HM_left[N.m]  HM_right[N.m]\n";

    std::vector<double> CL_ref, Cm_ref, HM_ref;
    std::vector<double> CLalpha, Cmalpha;
    bool bHMSymmetric = true;
    bool bAllOpps = true;
    for(double delta : ELEVON_ANGLES)
    {
        PlanePolar *pPolar = makePolar(pPlane, xfl::T1POLAR);
        setSymmetricElevons(pPolar, delta);
        pPolar->setFlapCtrlsName(std::format("elevons {:+g}", delta));
        insertPolar(pPlane, pPolar, std::format(" d={:+g}", delta));

        std::vector<PlaneOpp*> opps = runTask(pPlane, pPolar, ALPHAS);
        bAllOpps = bAllOpps && opps.size()==ALPHAS.size();
        for(PlaneOpp const *pPOpp : opps)
        {
            std::vector<double> const &hm = pPOpp->WOpp(0).m_FlapMoment;
            double hml = hm.size()>0 ? hm.front() : 0.0;
            double hmr = hm.size()>1 ? hm.back()  : 0.0;
            std::cout << std::format("  {:8.1f}  {:8.1f}  {:10.5f}  {:10.5f}  {:12.5f}  {:12.5f}\n",
                                     delta, pPOpp->alpha(), pPOpp->aeroForces().CL(), pPOpp->aeroForces().Cm(), hml, hmr);
            bHMSymmetric = bHMSymmetric && hm.size()==2 && nearlyEqual(hml, hmr, TOL_SYM);
        }

        PlaneOpp const *pRef = oppAt(opps, ALPHA_REF);
        PlaneOpp const *pLo  = oppAt(opps, ALPHAS.front());
        PlaneOpp const *pHi  = oppAt(opps, ALPHAS.back());
        if(pRef && pLo && pHi && !pRef->WOpp(0).m_FlapMoment.empty())
        {
            CL_ref.push_back(pRef->aeroForces().CL());
            Cm_ref.push_back(pRef->aeroForces().Cm());
            HM_ref.push_back(pRef->WOpp(0).m_FlapMoment.front());
            double dalpha = pHi->alpha()-pLo->alpha();
            CLalpha.push_back((pHi->aeroForces().CL()-pLo->aeroForces().CL())/dalpha);
            Cmalpha.push_back((pHi->aeroForces().Cm()-pLo->aeroForces().Cm())/dalpha);
        }
    }

    bool bAllPolars = CL_ref.size()==ELEVON_ANGLES.size();
    if(!bAllPolars)
    {
        check(false, "reference operating points available for every elevon angle");
        globals::deleteObjects();
        return 1;
    }
    double const ddelta = ELEVON_ANGLES.back()-ELEVON_ANGLES.front();
    double CLdelta = (CL_ref.back()-CL_ref.front())/ddelta;
    double Cmdelta = (Cm_ref.back()-Cm_ref.front())/ddelta;
    size_t iZero = 0; // index of the undeflected case
    for(size_t i=0; i<ELEVON_ANGLES.size(); i++)
        if(std::fabs(ELEVON_ANGLES[i])<std::fabs(ELEVON_ANGLES[iZero])) iZero = i;
    double CLa0 = CLalpha.at(iZero);
    double Cma0 = Cmalpha.at(iZero);
    // flap effectiveness: dCL/ddelta = tau * dCL/dalpha * (flapped area fraction), rough estimate
    double flappedFraction = (TIP_Y-KINK_Y)*(KINK_CHORD+TIP_CHORD)/ (KINK_Y*(ROOT_CHORD+KINK_CHORD) + (TIP_Y-KINK_Y)*(KINK_CHORD+TIP_CHORD));
    double tau = (CLa0>0.0 && flappedFraction>0.0) ? CLdelta/(CLa0*flappedFraction) : 0.0;
    double xnp = CLa0>0.0 ? pPlane->CoG_t().x - Cma0/CLa0*pPlane->mac() : 0.0;

    std::cout << std::format("\n  at alpha={:g}°: dCL/ddelta={:.5f}/°  dCm/ddelta={:.5f}/°\n", ALPHA_REF, CLdelta, Cmdelta);
    std::cout << std::format("  at delta=0:  dCL/dalpha={:.5f}/°  dCm/dalpha={:.5f}/°  -> neutral point x={:.4f} m, static margin={:.1f} % MAC\n",
                             CLa0, Cma0, xnp, (xnp-pPlane->CoG_t().x)/pPlane->mac()*100.0);
    std::cout << std::format("  flap effectiveness tau ~ {:.2f} (flapped area fraction {:.2f})\n", tau, flappedFraction);

    std::cout << "\nChecks: type 1 elevon sweep\n";
    check(bAllOpps, "all operating points converged");
    check(isStrictlyMonotonic(CL_ref, true),  "CL increases with elevon angle (+ = TE down)");
    check(isStrictlyMonotonic(Cm_ref, false), "Cm decreases with elevon angle (nose-down for TE down)");
    check(isStrictlyMonotonic(HM_ref, false), "hinge moment decreases with elevon angle (air load opposes the deflection)");
    check(bHMSymmetric, "left and right hinge moments equal for symmetric deflection");
    check(CLa0>0.0 && Cma0<0.0, "statically stable: dCL/dalpha > 0, dCm/dalpha < 0");
    check(tau>TAU_MIN && tau<TAU_MAX, std::format("flap effectiveness within [{:g}, {:g}]", TAU_MIN, TAU_MAX));

    // ------------------------------------------------------------------------
    // 2. Type 7 polar: elevon angle = control variable, trim + control derivatives
    // ------------------------------------------------------------------------
    PlanePolar *pT7 = makePolar(pPlane, xfl::T7POLAR);
    setSymmetricElevons(pT7, 1.0); // gain in °/ctrl unit -> ctrl = elevon angle in °
    pT7->setFlapCtrlsName("elevon trim");
    // AVL controls: gains over all flaps of the plane, numbered left to right
    pT7->addAVLControl(AngleControl("pitch", {1.0,  1.0}));
    pT7->addAVLControl(AngleControl("roll",  {1.0, -1.0}));
    insertPolar(pPlane, pT7, " elevons");

    std::vector<PlaneOpp*> t7opps = runTask(pPlane, pT7, TRIM_ANGLES);

    std::cout << "\nType 7 polar: trimmed conditions for each elevon angle (Cm = 0)\n";
    std::cout << "  delta[°]  alpha_eq[°]  V_trim[m/s]      CL     Mde(pitch)  Lde(pitch)  Mde(roll)  Lde(roll)\n";
    std::vector<double> alphaEq, vTrim;
    bool bControlSymmetry = true;
    for(PlaneOpp const *pPOpp : t7opps)
    {
        StabDerivatives const &sd = pPOpp->m_SD;
        bool bHasCtrls = sd.Mde.size()==2 && sd.Lde.size()==2;
        double mp = bHasCtrls ? sd.Mde[0] : 0.0, lp = bHasCtrls ? sd.Lde[0] : 0.0;
        double mr = bHasCtrls ? sd.Mde[1] : 0.0, lr = bHasCtrls ? sd.Lde[1] : 0.0;
        std::cout << std::format("  {:8.1f}  {:11.3f}  {:11.3f}  {:8.4f}  {:10.5f}  {:10.5f}  {:9.5f}  {:9.5f}\n",
                                 pPOpp->ctrl(), pPOpp->alpha(), pPOpp->QInf(), pPOpp->aeroForces().CL(), mp, lp, mr, lr);
        alphaEq.push_back(pPOpp->alpha());
        vTrim.push_back(pPOpp->QInf());
        // pitch mix must not roll, roll mix must not pitch
        bControlSymmetry = bControlSymmetry && bHasCtrls
                        && std::fabs(lp) < TOL_CROSS*std::fabs(mp)
                        && std::fabs(mr) < TOL_CROSS*std::fabs(lr);
    }

    std::cout << "\nChecks: type 7 trim sweep\n";
    check(t7opps.size()==TRIM_ANGLES.size(), "trim found for every elevon angle");
    check(isStrictlyMonotonic(alphaEq, false), "trimmed alpha decreases with elevon angle");
    check(isStrictlyMonotonic(vTrim, true),    "trim speed increases with elevon angle");
    check(bControlSymmetry, "pitch mix gives no roll moment, roll mix gives no pitch moment");

    // ------------------------------------------------------------------------
    // 3. Time response of a trimmed condition (issue #8): elevon input -> response,
    //    core functions compared with the former GUI code (legacytimeresponse.h)
    //    Not covered here: the connection of the GUI (StabTimeCtrls, Stab3dCtrls), the
    //    stop on divergence and the singular modal matrix; this reference case is stable
    //    enough and its modal matrix is regular.
    //    The deviation is required to be exactly 0: same expressions in the same order,
    //    same compiler. On other platforms (e.g. arm64, where the compiler may contract
    //    to FMA instructions differently in the two copies) it may differ in the last bits.
    // ------------------------------------------------------------------------
    std::cout << "\nTime response (flow5-lib, stability::...) vs former GUI code\n";
    PlaneOpp const *pTrim = nullptr;
    for(PlaneOpp const *pPOpp : t7opps)
        if(std::fabs(pPOpp->ctrl()-TIME_TRIM_ANGLE)<ANGLEPRECISION) pTrim = pPOpp;
    bool bTimeOK = pTrim!=nullptr;
    double devForced=0, devPerturb=0, devPosition=0;
    if(pTrim)
    {
        std::cout << std::format("  trimmed condition: delta={:g}°  alpha={:.3f}°  V={:.3f} m/s\n", pTrim->ctrl(), pTrim->alpha(), pTrim->QInf());
        for(int i=0; i<8; i++)
            std::cout << std::format("  eigenvalue {:d}: {:12.5f} {:+12.5f}i\n", i, pTrim->m_EigenValue[i].real(), pTrim->m_EigenValue[i].imag());

        // the control history as defined in the GUI: a B-spline in the input graph
        BSpline spline;
        for(auto const &pt : ELEVON_PULSE) spline.appendControlPoint(pt[0], pt[1]);
        spline.updateSpline();
        spline.makeCurve();
        stability::ControlHistory ctrl;
        for(int io=0; io<spline.outputSize(); io++)
        {
            ctrl.m_Time.push_back(spline.outputPt(io).x);
            ctrl.m_Value.push_back(spline.outputPt(io).y);
        }

        double peakq=0, peaktheta=0, peakp=0, firstq=0, firstp=0;
        for(auto const &setting : TIME_SETTINGS) // {deltaT, totalTime} as entered in the GUI
        {
            double const deltaT = setting[0], totalTime = setting[1];
            // time step logic of the GUI, see StabTimeCtrls::fillCurvesForcedResponse
            double dt = totalTime/1000.;
            if(dt<deltaT) dt = deltaT;
            int nSteps       = std::min(1000, int(totalTime/dt));
            int plotInterval = std::max(1,    int(nSteps/200));

            for(int iCtrl=0; iCtrl<pT7->nAVLCtrls(); iCtrl++)
            {
                for(bool bLong : {true, false})
                {
                    legacy::LegacyCurve ref[4];
                    legacy::fillCurvesForcedResponse(pTrim, ref, bLong, iCtrl, spline, deltaT, totalTime);
                    stability::TimeResponse resp;
                    bTimeOK = stability::forcedResponse(*pTrim, bLong, iCtrl, ctrl, dt, nSteps, resp) && bTimeOK;
                    devForced = std::max(devForced, maxDeviation(ref, forcedCurves(resp, bLong, plotInterval)));
                    for(auto const &y : resp.m_State)
                    {
                        if(bLong && iCtrl==0)
                        {
                            if(firstq==0.0) firstq = y[2];
                            if(std::fabs(y[2])>std::fabs(peakq))     peakq = y[2];
                            if(std::fabs(y[3])>std::fabs(peaktheta)) peaktheta = y[3];
                        }
                        if(!bLong && iCtrl==1)
                        {
                            if(firstp==0.0) firstp = y[1];
                            if(std::fabs(y[1])>std::fabs(peakp)) peakp = y[1];
                        }
                    }
                }
            }

            double const stabVar[]{INITIAL_U, INITIAL_W, INITIAL_Q};
            for(bool bLong : {true, false})
            {
                legacy::LegacyCurve ref[4];
                legacy::fillCurvesPerturbation(pTrim, ref, bLong, legacy::INITIALCONDITIONS, 0, stabVar, deltaT, totalTime);
                stability::TimeResponse resp;
                bTimeOK = stability::initialConditionResponse(*pTrim, bLong, {stabVar[0], stabVar[1], stabVar[2], 0.0}, dt, nSteps, resp) && bTimeOK;
                devPerturb = std::max(devPerturb, maxDeviation(ref, perturbationCurves(resp, bLong)));
            }
            for(int iMode=0; iMode<8; iMode++)
            {
                legacy::LegacyCurve ref[4];
                legacy::fillCurvesPerturbation(pTrim, ref, iMode<4, legacy::MODALRESPONSE, iMode, stabVar, deltaT, totalTime);
                stability::TimeResponse resp;
                bTimeOK = stability::modalResponse(*pTrim, iMode, dt, nSteps, resp) && bTimeOK;
                devPerturb = std::max(devPerturb, maxDeviation(ref, perturbationCurves(resp, iMode<4)));
            }
        }

        for(int iMode=-1; iMode<=8; iMode++) // includes the invalid indices
        {
            for(int it=0; it<=MODE_TIME_STEPS; it++)
            {
                double t = it*MODE_TIME_STEP;
                // the former GUI code never received a mode index > 7: the expected result is 0
                double ref[6]{0, 0, 0, 0, 0, 0};
                std::array<double, 6> dof;
                if(iMode<=7) legacy::getPosition(pTrim, iMode, t, ref);
                stability::modePosition(*pTrim, iMode, t, dof);
                for(int i=0; i<6; i++)
                {
                    double d = std::fabs(dof[i]-ref[i]);
                    devPosition = std::isnan(d) ? INFINITY : std::max(devPosition, d);
                }
            }
        }

        std::cout << std::format("  elevon pulse (pitch control): peak q={:.3f}°/s  peak theta={:.3f}°\n", peakq*180.0/PI, peaktheta*180.0/PI);
        std::cout << std::format("  elevon pulse (roll control):  peak p={:.3f}°/s\n", peakp*180.0/PI);
        std::cout << std::format("  max. deviation core vs GUI code: forced={:g}  initial/modal={:g}  mode position={:g}\n",
                                 devForced, devPerturb, devPosition);
        // roll control {+1,-1}: left elevon TE down, right elevon TE up
        double const Lde = pTrim->m_SD.Lde.at(1);
        std::cout << "\nChecks: time response\n";
        check(bTimeOK, "core functions accept the trimmed type 7 condition");
        check(devForced==0.0,   "forced response identical to the former GUI code (all controls, both directions)");
        check(devPerturb==0.0,  "initial condition and modal responses identical to the former GUI code");
        check(devPosition==0.0, "mode animation positions identical to the former GUI code");
        check(firstq<0.0, "elevon pulse TE down pitches the nose down (q < 0 at the start)");
        check(firstp*Lde>0.0, "differential elevon starts rolling in the direction of the roll moment Lde");
    }
    else check(false, "trimmed type 7 condition for the time response");

    // ------------------------------------------------------------------------
    // 4. XML round trip of the type 7 polar with the existing writer/reader
    // ------------------------------------------------------------------------
    std::filesystem::path xmlpath = std::filesystem::temp_directory_path() / "FlyingWingFlaps_T7.xml";
    bool bXmlOK = false;
    {
        QFile xfile(QString::fromStdString(xmlpath.string()));
        if(xfile.open(QIODevice::WriteOnly | QIODevice::Text))
        {
            XmlPlanePolarWriter writer(xfile);
            writer.writeXMLWPolar(pT7);
            xfile.close();

            std::string logmsg;
            PlanePolar *pRead = io::importAnalysisFromXML(xmlpath.string(), logmsg);
            if(pRead)
            {
                bXmlOK = pRead->isType7() && pRead->nFlapCtrls()==pT7->nFlapCtrls()
                      && pRead->nAVLCtrls()==pT7->nAVLCtrls();
                for(int iw=0; bXmlOK && iw<pT7->nFlapCtrls(); iw++)
                    for(int i=0; bXmlOK && i<pT7->nFlapCtrls(iw); i++)
                        bXmlOK = nearlyEqual(pRead->flapAngleValue(iw, i), pT7->flapAngleValue(iw, i), TOL_XML);
                for(int ic=0; bXmlOK && ic<pT7->nAVLCtrls(); ic++)
                {
                    bXmlOK = pRead->AVLCtrlName(ic)==pT7->AVLCtrlName(ic);
                    for(int i=0; bXmlOK && i<pT7->AVLCtrl(ic).nValues(); i++)
                        bXmlOK = nearlyEqual(pRead->AVLGain(ic, i), pT7->AVLGain(ic, i), TOL_XML);
                }
                delete pRead;
            }
            else std::cerr << logmsg << std::endl;
        }
    }
    std::cout << "\nChecks: XML\n";
    check(bXmlOK, "type 7 polar: Flap_settings and AVL_controls survive the XML round trip (" + xmlpath.string() + ")");

    // save the project for inspection in the GUI
    std::filesystem::path projectpath = std::filesystem::temp_directory_path() / "FlyingWingFlaps.fl5";
    std::string logmsg;
    if(io::saveProject(projectpath.string(), logmsg))
        std::cout << "\nSaved the project to " << projectpath.string() << std::endl;
    else
        std::cerr << logmsg << std::endl;

    // ------------------------------------------------------------------------
    // 5. XML export of the plane, foils by name or as .dat files (#23)
    //    last check: reading the .dat files back replaces the foils (and their hinges)
    // ------------------------------------------------------------------------
    std::cout << "\nChecks: plane XML\n";
    std::filesystem::path const xmldir = std::filesystem::temp_directory_path() / "FlyingWingFlaps_plane";
    std::filesystem::path const planexml = xmldir / "plane.xml";
    std::vector<std::string> const foilnames = {pRootFoil->name(), pElevonFoil->name()};
    for(bool bWriteFoils : {false, true})
    {
        std::filesystem::remove_all(xmldir);
        std::filesystem::create_directories(xmldir);
        QFile xfile(QString::fromStdString(planexml.string()));
        if(xfile.open(QIODevice::WriteOnly | QIODevice::Text))
        {
            XmlPlaneWriter writer(xfile);
            writer.writeXMLPlane(*pPlane, bWriteFoils);
            xfile.close();
        }
        int nDatFiles = 0;
        for(std::string const &foilname : foilnames)
            if(std::filesystem::exists(xmldir / (foilname + ".dat"))) nDatFiles++;

        if(!bWriteFoils)
        {
            check(nDatFiles==0, "plane XML with foil names: no .dat files written");
            continue;
        }
        check(nDatFiles==int(foilnames.size()), "plane XML with foil files: every referenced .dat file written");

        std::string xmllog;
        PlaneXfl *pRead = io::importPlaneFromXML(planexml.string(), xmllog);
        bool bReadOK = pRead && pRead->nWings()==pPlane->nWings();
        for(int iw=0; bReadOK && iw<pPlane->nWings(); iw++)
        {
            WingXfl const *pSrc = pPlane->wingAt(iw);
            WingXfl const *pDst = pRead->wingAt(iw);
            bReadOK = pDst->nSections()==pSrc->nSections();
            for(int is=0; bReadOK && is<pSrc->nSections(); is++)
            {
                bReadOK = pDst->section(is).leftFoilName()==pSrc->section(is).leftFoilName()
                       && pDst->section(is).rightFoilName()==pSrc->section(is).rightFoilName();
            }
        }
        if(!pRead) std::cerr << xmllog << std::endl;
        delete pRead;
        check(bReadOK, "plane XML with foil files: foils read back from the written .dat files (" + xmldir.string() + ")");
    }

    globals::deleteObjects();

    std::cout << std::format("\n{:d} check(s) failed\n", g_nFailed);
    return g_nFailed==0 ? 0 : 1;
}
