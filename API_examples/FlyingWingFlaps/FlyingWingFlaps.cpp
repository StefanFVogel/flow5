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
      4. writes the type 7 polar with the existing XML writer, reads it
         back and compares the flap settings and AVL gains
      5. checks the physical plausibility of the results; the exit code is
         0 if all checks pass, 1 otherwise

    Conventions verified in the flow5-lib sources (see docs/flaps.md):
      - flaps are numbered per wing from the left tip to the right tip
      - flap angle > 0 is trailing edge down
      - a wing panel (Surface) carries a flap only if the foils at both of
        its ends have a TE flap; LE flaps are not used in 3D analyses

*****************************************************************************/

#include <cmath>
#include <cstdio>
#include <filesystem>
#include <format>
#include <iostream>
#include <string>
#include <vector>

#include <QFile>

#include <api.h>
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
#include <units.h>
#include <wingopp.h>
#include <wingxfl.h>
#include <xmlplanepolarwriter.h>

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
    // 3. XML round trip of the type 7 polar with the existing writer/reader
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

    globals::deleteObjects();

    std::cout << std::format("\n{:d} check(s) failed\n", g_nFailed);
    return g_nFailed==0 ? 0 : 1;
}
