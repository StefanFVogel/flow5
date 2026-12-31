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

// Python bindings (nanobind) for the flow5 2D core: foils, polars and XFoil analyses.
// Ownership and locking: see session.h.

#include <algorithm>
#include <cmath>
#include <memory>
#include <optional>
#include <string>
#include <tuple>
#include <vector>

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <api.h>
#include <foil.h>
#include <geom_params.h>
#include <objects2d.h>
#include <objects2d_globals.h>
#include <polar.h>
#include <xfoil_params.h>
#include <xfoiltask.h>

#include "foil_handles.h"
#include "session.h"
#include "stability_result.h"

namespace nb = nanobind;
using namespace flow5py;

namespace
{

    constexpr int MAX_FOIL_NODES = IQX - 2; // XFoil::abcopy() rejects more nodes, after filling fixed-size buffers
    constexpr int MIN_NACA_PANELS = 20;
    constexpr int MAX_NACA_PANELS = MAX_FOIL_NODES - 4;
    constexpr int MAX_NACA_DIGITS = 99999;
    constexpr int MAX_POINTS_PER_RUN = 1000;
    constexpr int MAX_FLAP_ANGLES_PER_RANGE = 100; // XFoilTask::thetaSequence() silently stops after 100 angles
    constexpr double MIN_REYNOLDS_STEP = 1.0;      // XFoilTask::ReSequence() ends REYNOLDSPRECISION past the end value
    constexpr double MAX_ALPHA = 90.0;

    using Array2d = nb::ndarray<nb::numpy, double, nb::ndim<2>>;

    FoilHandle storeFoil(Foil *pFoil, std::string const &name)
    {
        if(name.empty() || Objects2d::foilExists(name))
        {
            delete pFoil;
            throw std::invalid_argument(name.empty() ? "foil name must not be empty"
                                                     : "a foil named '" + name + "' already exists");
        }
        pFoil->setName(name);
        Objects2d::insertThisFoil(pFoil);
        return {name, g_session};
    }


    FoilHandle makeNaca(int digits, int panels, std::optional<std::string> const &name)
    {
        ensureIdle();
        if(digits <= 0 || digits > MAX_NACA_DIGITS)
            throw std::invalid_argument("NACA designation must be a 4- or 5-digit number");
        if(panels < MIN_NACA_PANELS || panels > MAX_NACA_PANELS)
            throw std::invalid_argument("panels must be in [" + std::to_string(MIN_NACA_PANELS) + ", " +
                                        std::to_string(MAX_NACA_PANELS) + "]");

        auto *pFoil = new Foil;
        if(!Objects2d::makeNacaFoil(pFoil, digits, panels))
        {
            delete pFoil;
            throw std::invalid_argument("invalid NACA designation " + std::to_string(digits));
        }
        return storeFoil(pFoil, name.value_or("NACA " + std::to_string(digits)));
    }


    FoilHandle loadDat(std::string const &path, std::optional<std::string> const &name)
    {
        ensureIdle();
        ensureFile(path, "foil");

        auto *pFoil = new Foil;
        int errorLine = -1;
        if(!foil::readFoilFile(path, pFoil, errorLine) || pFoil->nBaseNodes() < 3)
        {
            delete pFoil;
            throw std::invalid_argument("cannot read foil coordinates from " + path);
        }
        if(std::max(pFoil->nNodes(), pFoil->nBaseNodes()) > MAX_FOIL_NODES)
        {
            delete pFoil;
            throw std::invalid_argument("foil has more than " + std::to_string(MAX_FOIL_NODES) +
                                        " nodes, which XFoil cannot analyse; repanel it first");
        }
        return storeFoil(pFoil, name.value_or(pFoil->name()));
    }


    FoilHandle findFoil(std::string const &name)
    {
        ensureIdle();
        if(!Objects2d::foil(name))
            throw std::invalid_argument("no foil named '" + name + "'");
        return {name, g_session};
    }


    Array2d foilCoordinates(FoilHandle const &handle)
    {
        Foil const *pFoil = handle.get();
        std::size_t const n = std::size_t(pFoil->nNodes());
        auto *xy = new double[2 * n];
        for(std::size_t k = 0; k < n; ++k)
        {
            xy[2 * k] = pFoil->x(int(k));
            xy[2 * k + 1] = pFoil->y(int(k));
        }
        nb::capsule owner(xy, [](void *p) noexcept
                          { delete[] static_cast<double *>(p); });
        return Array2d(xy, {n, 2}, owner);
    }


    void repanelFoil(FoilHandle const &handle, int panels, double bunching)
    {
        if(panels < MIN_NACA_PANELS || panels > MAX_NACA_PANELS)
            throw std::invalid_argument("panels must be in [" + std::to_string(MIN_NACA_PANELS) + ", " +
                                        std::to_string(MAX_NACA_PANELS) + "]");
        if(!(bunching >= 0.0 && bunching <= 1.0))
            throw std::invalid_argument("bunching must be in [0, 1] (0: none, 1: maximum)");
        if(!handle.get()->rePanel(panels, bunching))
            throw std::runtime_error("repanelling foil '" + handle.m_Name + "' failed");
    }


    void validateHinge(double xHinge, double yHinge)
    {
        if(!(xHinge > 0.0 && xHinge < 1.0) || !(yHinge >= 0.0 && yHinge <= 1.0))
            throw std::invalid_argument("require 0 < x_hinge < 1 (x/c) and 0 <= y_hinge <= 1 (fraction of thickness)");
    }


    void setTEFlap(FoilHandle const &handle, double xHinge, double yHinge)
    {
        validateHinge(xHinge, yHinge);
        // the deflection stays 0 on the foil: since flow5 v7.50 it belongs to the polar
        handle.get()->setTEFlapData(true, xHinge, yHinge, 0.0);
    }


    void setLEFlap(FoilHandle const &handle, double xHinge, double yHinge)
    {
        validateHinge(xHinge, yHinge);
        handle.get()->setLEFlapData(true, xHinge, yHinge, 0.0);
    }


    using Hinge = std::optional<std::tuple<double, double>>;

    Hinge TEHinge(FoilHandle const &handle)
    {
        Foil const *pFoil = handle.get();
        return pFoil->hasTEFlap() ? Hinge{{pFoil->TEXHinge(), pFoil->TEYHinge()}} : std::nullopt;
    }


    Hinge LEHinge(FoilHandle const &handle)
    {
        Foil const *pFoil = handle.get();
        return pFoil->hasLEFlap() ? Hinge{{pFoil->LEXHinge(), pFoil->LEYHinge()}} : std::nullopt;
    }


    FoilHandle interpolateFoils(FoilHandle const &first, FoilHandle const &second, double fraction,
                                std::string const &name)
    {
        Foil *pFoil1 = first.get();
        Foil *pFoil2 = second.get();
        if(!(fraction >= 0.0 && fraction <= 1.0))
            throw std::invalid_argument("fraction must be in [0, 1] (0: first foil, 1: second foil)");
        // Foil::interpolate blends the camber lines and thickness point by point
        if(pFoil1->baseCbLine().size() != pFoil2->baseCbLine().size() ||
           pFoil1->thickness().size() != pFoil2->thickness().size())
            throw std::invalid_argument("foils '" + first.m_Name + "' and '" + second.m_Name +
                                        "' have different camber line resolutions and cannot be interpolated");
        if(name.empty() || Objects2d::foilExists(name))
            throw std::invalid_argument(name.empty() ? "foil name must not be empty"
                                                     : "a foil named '" + name + "' already exists");

        auto *pFoil = new Foil;
        foil::interpolateFoils(pFoil, pFoil1, pFoil2, fraction);
        // interpolateFoils keeps the spline, LE and TE of the copied source foil; without this,
        // a later repanel() would rebuild the source foil instead of the blend
        if(!pFoil->initGeometry())
        {
            delete pFoil;
            throw std::runtime_error("interpolating foils '" + first.m_Name + "' and '" + second.m_Name + "' failed");
        }
        // the copy step takes the hinges of one source foil; set them explicitly on the result instead
        pFoil->setTEFlap(false);
        pFoil->setLEFlap(false);
        return storeFoil(pFoil, name);
    }


    std::string foilToDat(FoilHandle const &handle)
    {
        std::string text;
        if(!handle.get()->exportFoilToDat(text))
            throw std::runtime_error("exporting foil '" + handle.m_Name + "' failed");
        return text;
    }


    void validateFlow(double reynolds, double mach, double ncrit, double xtrTop, double xtrBot)
    {
        if(!std::isfinite(reynolds) || !(reynolds > 0.0))
            throw std::invalid_argument("reynolds must be finite and > 0");
        if(!(mach >= 0.0 && mach < 1.0))
            throw std::invalid_argument("mach must be in [0, 1)");
        if(!std::isfinite(ncrit) || !(ncrit > 0.0))
            throw std::invalid_argument("ncrit must be finite and > 0");
        if(!(xtrTop >= 0.0 && xtrTop <= 1.0) || !(xtrBot >= 0.0 && xtrBot <= 1.0))
            throw std::invalid_argument("forced transition locations must be in [0, 1] (x/c)");
    }


    xfl::enumPolarType foilPolarType(int type)
    {
        switch(type)
        {
            case 1: return xfl::T1POLAR;
            case 2: return xfl::T2POLAR;
            case 3: return xfl::T3POLAR;
            case 4: return xfl::T4POLAR;
            case 6: return xfl::T6POLAR;
            default: throw std::invalid_argument("foil polar type must be 1, 2, 3, 4 or 6");
        }
    }


    // reynolds: Re (type 1), Re.sqrt(CL) (type 2), Re.CL (type 3), Re (type 6); ignored for type 4, which runs over Re
    // alpha [deg]: types 4 and 6; flap_angle [deg]: trailing-edge flap of types 1 to 4, type 6 runs over it
    PolarHandle makeFoilPolar(FoilHandle const &foilHandle, std::string const &name, int type, double reynolds,
                              double alpha, double mach, double ncrit, double xtrTop, double xtrBot, double flapAngle)
    {
        Foil const *pFoil = foilHandle.get();
        xfl::enumPolarType const polarType = foilPolarType(type);
        if(name.empty())
            throw std::invalid_argument("polar name must not be empty");
        validateFlow(polarType == xfl::T4POLAR ? 1.0 : reynolds, mach, ncrit, xtrTop, xtrBot);
        if(!(std::fabs(alpha) <= MAX_ALPHA) || !std::isfinite(flapAngle))
            throw std::invalid_argument("alpha must be in [-90, 90] and flap_angle finite [deg]");
        if(polarType == xfl::T4POLAR && reynolds != 0.0)
            throw std::invalid_argument("type 4 polars run over the Reynolds number; pass reynolds = 0");
        if(polarType == xfl::T6POLAR && flapAngle != 0.0)
            throw std::invalid_argument("type 6 polars run over the flap angle; pass flap_angle = 0");
        if(Objects2d::polar(pFoil, name))
            throw std::invalid_argument("foil '" + pFoil->name() + "' already has a polar named '" + name + "'");

        double const spec = polarType == xfl::T4POLAR ? alpha : reynolds;
        Polar *pPolar = Objects2d::createPolar(pFoil, polarType, spec, mach, ncrit, xtrTop, xtrBot);
        pPolar->setName(name);
        if(polarType == xfl::T6POLAR)
            pPolar->setAoaSpec(alpha);
        pPolar->setTEFlapAngle(flapAngle);
        Objects2d::insertPolar(pPolar);
        return {pFoil->name(), name, g_session};
    }


    PolarHandle makeFixedSpeedPolar(FoilHandle const &foilHandle, std::string const &name, double reynolds,
                                    double mach, double ncrit, double xtrTop, double xtrBot)
    {
        return makeFoilPolar(foilHandle, name, 1, reynolds, 0.0, mach, ncrit, xtrTop, xtrBot, 0.0);
    }


    using PolarData = nb::typed<nb::dict, std::string, Array1d>;

    PolarData polarData(PolarHandle const &handle)
    {
        Polar const *pPolar = handle.get();
        PolarData data;
        data["alpha"] = toNumpy(pPolar->m_Alpha);
        data["cl"] = toNumpy(pPolar->m_Cl);
        data["cd"] = toNumpy(pPolar->m_Cd);
        data["cdp"] = toNumpy(pPolar->m_Cdp);
        data["cm"] = toNumpy(pPolar->m_Cm);
        data["xtr_top"] = toNumpy(pPolar->m_XTrTop);
        data["xtr_bot"] = toNumpy(pPolar->m_XTrBot);
        data["xcp"] = toNumpy(pPolar->m_XCp);
        data["cpmin"] = toNumpy(pPolar->m_Cpmn);
        data["hinge_moment"] = toNumpy(pPolar->m_HMom);
        data["reynolds"] = toNumpy(pPolar->m_Re);
        data["control"] = toNumpy(pPolar->m_Control);
        return data;
    }


    std::string polarExport(PolarHandle const &handle)
    {
        std::string text;
        handle.get()->exportToString(text, false, true);
        return text;
    }


    using AnalysisRanges = std::vector<std::tuple<double, double, double>>;

    void validateRanges(AnalysisRanges const &ranges, Polar const *pPolar)
    {
        if(ranges.empty())
            throw std::invalid_argument("at least one range is required");
        double points = 0.0;
        for(auto const &[start, end, step] : ranges)
        {
            if(!std::isfinite(start) || !std::isfinite(end) || !std::isfinite(step) || step == 0.0)
                throw std::invalid_argument("range needs finite (start, end, step) with step != 0");
            double rangePoints = std::floor(std::fabs(end - start) / std::fabs(step)) + 1.0;
            if(pPolar->isFixedaoaPolar())
            {
                if(!(std::min(start, end) > 0.0) || std::fabs(step) < MIN_REYNOLDS_STEP)
                    throw std::invalid_argument("type 4 polars run over the Reynolds number; range values must be > 0 "
                                                "and the step >= 1");
                rangePoints = std::floor((std::fabs(end - start) + REYNOLDSPRECISION) / std::fabs(step)) + 1.0;
            }
            if(pPolar->isControlPolar() && rangePoints > MAX_FLAP_ANGLES_PER_RANGE)
                throw std::invalid_argument("a type 6 range has at most " + std::to_string(MAX_FLAP_ANGLES_PER_RANGE) +
                                            " flap angles (core limit)");
            points += rangePoints;
        }
        if(points > MAX_POINTS_PER_RUN)
            throw std::invalid_argument("ranges exceed " + std::to_string(MAX_POINTS_PER_RUN) + " points per run");
    }


    void validateRun(Polar const *pPolar, Foil const *pFoil, bool bClSequence)
    {
        if(!pPolar->isType123() && !pPolar->isType4() && !pPolar->isType6())
            throw std::invalid_argument("polar '" + pPolar->name() + "' is not a foil polar of type 1, 2, 3, 4 or 6");
        if(bClSequence && !pPolar->isType123())
            throw std::invalid_argument("a CL sequence needs a type 1, 2 or 3 polar");
        bool const deflected = pPolar->isControlPolar() || std::fabs(pPolar->TEFlapAngle()) > FLAPANGLEPRECISION;
        if(deflected && !pFoil->hasTEFlap())
            throw std::invalid_argument("foil '" + pFoil->name() + "' has no trailing-edge flap; call set_te_flap first");
    }


    // log and whether points failed to converge or the core stopped the run early (XFoilTask::hasErrors)
    using XFoilRun = std::tuple<std::string, bool>;

    XFoilRun runFoilPolar(PolarHandle const &polarHandle, AnalysisRanges const &ranges, bool bClSequence)
    {
        Polar *pPolar = polarHandle.get();
        Foil *pFoil = FoilHandle{polarHandle.m_FoilName, polarHandle.m_Session}.get();
        validateRun(pPolar, pFoil, bClSequence);
        validateRanges(ranges, pPolar);

        // ~8 MB of XFoil work arrays: heap, not stack (thread stacks are smaller)
        auto pTask = std::make_unique<XFoilTask>();
        if(!pTask->initialize(*pFoil, pPolar, false)) // false: results go into the polar, OpPoint objects are discarded
            throw std::runtime_error("XFoil could not be initialised for foil '" + pFoil->name() + "':\n" + pTask->log());
        pTask->setAoAAnalysis(!bClSequence);
        for(auto const &[start, end, step] : ranges)
            pTask->appendRange(true, start, end, step);

        {
            AnalysisGuard guard;
            nb::gil_scoped_release release;
            pTask->run();
        }
        return {pTask->log(), pTask->hasErrors()};
    }


    std::string runXfoil(PolarHandle const &polarHandle, AnalysisRanges const &ranges, bool bClSequence)
    {
        return std::get<0>(runFoilPolar(polarHandle, ranges, bClSequence));
    }

} // namespace


void flow5py::resetSession()
{
    ensureIdle();
    globals::deleteObjects();
    ++g_session;
}


NB_MODULE(_core, m)
{
    m.doc() = "Low-level bindings to the flow5 C++ core (one object database per process).";

    nb::class_<FoilHandle>(m, "Foil", "Handle to a foil stored in the process-wide object database.")
            .def_static("naca", &makeNaca, nb::arg("digits"), nb::arg("panels") = 100, nb::arg("name") = nb::none(),
                        "Create a NACA 4- or 5-digit foil and store it in the database.")
            .def_static("find", &findFoil, nb::arg("name"), "Handle to an existing foil of the database by name.")
            .def_static("from_dat", &loadDat, nb::arg("path"), nb::arg("name") = nb::none(),
                        "Load a foil from a .dat file (Selig or Lednicer format, either orientation) and store it in the "
                        "database.")
            .def_prop_ro("name", [](FoilHandle const &h)
                         { return h.get()->name(); })
            .def_prop_ro("coordinates", &foilCoordinates, nb::rv_policy::move, "Panel node coordinates as an (n, 2) array of x/c, y/c.")
            .def_prop_ro("max_thickness", [](FoilHandle const &h)
                         { return h.get()->maxThickness(); })
            .def_prop_ro("has_te_flap", [](FoilHandle const &h)
                         { return h.get()->hasTEFlap(); })
            .def("repanel", &repanelFoil, nb::arg("panels"), nb::arg("bunching"),
                 "Redistribute the panel nodes; call before creating polars or planes that use the foil.")
            .def("set_te_flap", &setTEFlap, nb::arg("x_hinge"), nb::arg("y_hinge") = 0.5,
                 "Add a trailing-edge flap hinge (x/c, fraction of thickness). The deflection is set on the polar; "
                 "a wing panel carries a flap only if the foils at both of its ends have one.")
            .def("set_le_flap", &setLEFlap, nb::arg("x_hinge"), nb::arg("y_hinge") = 0.5,
                 "Add a leading-edge flap hinge (x/c, fraction of thickness); used by 2D analyses only, "
                 "3D analyses ignore leading-edge flaps.")
            .def_prop_ro("te_hinge", &TEHinge, "Trailing-edge hinge (x/c, fraction of thickness), None without flap.")
            .def_prop_ro("le_hinge", &LEHinge, "Leading-edge hinge (x/c, fraction of thickness), None without flap.")
            .def_static("interpolate", &interpolateFoils, nb::arg("first"), nb::arg("second"), nb::arg("fraction"),
                        nb::arg("name"),
                        "Create a foil whose camber line and thickness are blended from two foils "
                        "(fraction 0: first, 1: second). The result has no hinges.")
            .def("to_dat", &foilToDat, "Foil coordinates in Selig .dat format (name line, then x y per node).")
            .def("properties", [](FoilHandle const &h, bool bLongForm)
                 { return h.get()->properties(bLongForm); }, nb::arg("long_form") = false)
            .def("__repr__", [](FoilHandle const &h)
                 { return "<flow5.Foil '" + h.m_Name + "'>"; });

    nb::class_<PolarHandle>(m, "Polar", "Handle to a foil polar stored in the process-wide object database.")
            .def_static("fixed_speed", &makeFixedSpeedPolar, nb::arg("foil"), nb::arg("name"), nb::arg("reynolds"),
                        nb::arg("mach") = 0.0, nb::arg("ncrit") = 9.0, nb::arg("xtr_top") = 1.0,
                        nb::arg("xtr_bot") = 1.0, "Create a type-1 (fixed Reynolds number) polar for a foil.")
            .def_prop_ro("name", [](PolarHandle const &h)
                         { return h.get()->name(); })
            .def_prop_ro("foil_name", [](PolarHandle const &h)
                         { return h.get()->foilName(); })
            .def_prop_ro("reynolds", [](PolarHandle const &h)
                         { return h.get()->Reynolds(); }, "Re (types 1, 6), Re.sqrt(CL) (type 2), Re.CL (type 3); not used by type 4.")
            .def_prop_ro("type", [](PolarHandle const &h)
                         { return int(h.get()->type()) + 1; }, "Polar type 1, 2, 3, 4 or 6.")
            .def_prop_ro("alpha", [](PolarHandle const &h)
                         { return h.get()->aoaSpec(); }, "Angle of attack [deg] of type 4 and 6 polars.")
            .def_prop_ro("flap_angle", [](PolarHandle const &h)
                         { return h.get()->TEFlapAngle(); }, "Trailing-edge flap angle [deg] of type 1 to 4 polars.")
            .def_prop_ro("size", [](PolarHandle const &h)
                         { return h.get()->dataSize(); })
            .def("data", &polarData, "Polar results as a dict of 1-D numpy arrays, sorted by alpha [deg].")
            .def("export_csv", &polarExport, "Polar header and results in flow5's CSV export format.")
            .def("__repr__", [](PolarHandle const &h)
                 { return "<flow5.Polar '" + h.m_Name + "' of '" + h.m_FoilName + "'>"; });

    m.def("make_foil_polar", &makeFoilPolar, nb::arg("foil"), nb::arg("name"), nb::arg("type"),
          nb::arg("reynolds"), nb::arg("alpha"), nb::arg("mach"), nb::arg("ncrit"), nb::arg("xtr_top"),
          nb::arg("xtr_bot"), nb::arg("flap_angle"),
          "Create a foil polar of type 1, 2, 3, 4 or 6; use flow5.create_foil_polar.");
    m.def("run_xfoil", &runXfoil, nb::arg("polar"), nb::arg("alpha_ranges"), nb::arg("cl_sequence") = false,
          "Run an XFoil analysis over (start, end, step) ranges of the running variable: alpha [deg] or, with "
          "cl_sequence, CL (types 1-3), Re (type 4), flap angle [deg] (type 6). The sweep direction follows "
          "start->end, step is used as a magnitude (as in the core). Results are stored in the polar. "
          "Releases the GIL while running. Returns the XFoil log.");
    m.def("run_foil_polar", &runFoilPolar, nb::arg("polar"), nb::arg("ranges"), nb::arg("cl_sequence"),
          "As run_xfoil; returns (log, errors), errors: points failed or the core stopped the run early. "
          "Use flow5.run_foil.");
    m.def(
            "foil_names",
            []()
            {
                ensureIdle();
                return Objects2d::foilNames();
            },
            "Names of all foils in the database.");
    bindGeometry(m); // registers Flap, used by Plane
    bindPlanes(m);
    bindAnalysis(m);
    bindStability(m);
    bindProject(m);
    m.def("reset", &resetSession, "Delete all objects in the database; existing handles become invalid.");
}
