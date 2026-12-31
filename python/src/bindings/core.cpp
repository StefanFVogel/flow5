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

    FoilHandle store_foil(Foil *foil, std::string const &name)
    {
        if(name.empty() || Objects2d::foilExists(name))
        {
            delete foil;
            throw std::invalid_argument(name.empty() ? "foil name must not be empty"
                                                     : "a foil named '" + name + "' already exists");
        }
        foil->setName(name);
        Objects2d::insertThisFoil(foil);
        return {name, g_session};
    }


    FoilHandle make_naca(int digits, int panels, std::optional<std::string> const &name)
    {
        ensure_idle();
        if(digits <= 0 || digits > MAX_NACA_DIGITS)
            throw std::invalid_argument("NACA designation must be a 4- or 5-digit number");
        if(panels < MIN_NACA_PANELS || panels > MAX_NACA_PANELS)
            throw std::invalid_argument("panels must be in [" + std::to_string(MIN_NACA_PANELS) + ", " +
                                        std::to_string(MAX_NACA_PANELS) + "]");

        auto *foil = new Foil;
        if(!Objects2d::makeNacaFoil(foil, digits, panels))
        {
            delete foil;
            throw std::invalid_argument("invalid NACA designation " + std::to_string(digits));
        }
        return store_foil(foil, name.value_or("NACA " + std::to_string(digits)));
    }


    FoilHandle load_dat(std::string const &path, std::optional<std::string> const &name)
    {
        ensure_idle();
        ensure_file(path, "foil");

        auto *foil = new Foil;
        int error_line = -1;
        if(!foil::readFoilFile(path, foil, error_line) || foil->nBaseNodes() < 3)
        {
            delete foil;
            throw std::invalid_argument("cannot read foil coordinates from " + path);
        }
        if(std::max(foil->nNodes(), foil->nBaseNodes()) > MAX_FOIL_NODES)
        {
            delete foil;
            throw std::invalid_argument("foil has more than " + std::to_string(MAX_FOIL_NODES) +
                                        " nodes, which XFoil cannot analyse; repanel it first");
        }
        return store_foil(foil, name.value_or(foil->name()));
    }


    FoilHandle find_foil(std::string const &name)
    {
        ensure_idle();
        if(!Objects2d::foil(name))
            throw std::invalid_argument("no foil named '" + name + "'");
        return {name, g_session};
    }


    Array2d foil_coordinates(FoilHandle const &handle)
    {
        Foil const *foil = handle.get();
        std::size_t const n = std::size_t(foil->nNodes());
        auto *xy = new double[2 * n];
        for(std::size_t k = 0; k < n; ++k)
        {
            xy[2 * k] = foil->x(int(k));
            xy[2 * k + 1] = foil->y(int(k));
        }
        nb::capsule owner(xy, [](void *p) noexcept
                          { delete[] static_cast<double *>(p); });
        return Array2d(xy, {n, 2}, owner);
    }


    void repanel_foil(FoilHandle const &handle, int panels, double bunching)
    {
        if(panels < MIN_NACA_PANELS || panels > MAX_NACA_PANELS)
            throw std::invalid_argument("panels must be in [" + std::to_string(MIN_NACA_PANELS) + ", " +
                                        std::to_string(MAX_NACA_PANELS) + "]");
        if(!(bunching >= 0.0 && bunching <= 1.0))
            throw std::invalid_argument("bunching must be in [0, 1] (0: none, 1: maximum)");
        if(!handle.get()->rePanel(panels, bunching))
            throw std::runtime_error("repanelling foil '" + handle.name + "' failed");
    }


    void validate_hinge(double x_hinge, double y_hinge)
    {
        if(!(x_hinge > 0.0 && x_hinge < 1.0) || !(y_hinge >= 0.0 && y_hinge <= 1.0))
            throw std::invalid_argument("require 0 < x_hinge < 1 (x/c) and 0 <= y_hinge <= 1 (fraction of thickness)");
    }


    void set_te_flap(FoilHandle const &handle, double x_hinge, double y_hinge)
    {
        validate_hinge(x_hinge, y_hinge);
        // the deflection stays 0 on the foil: since flow5 v7.50 it belongs to the polar
        handle.get()->setTEFlapData(true, x_hinge, y_hinge, 0.0);
    }


    void set_le_flap(FoilHandle const &handle, double x_hinge, double y_hinge)
    {
        validate_hinge(x_hinge, y_hinge);
        handle.get()->setLEFlapData(true, x_hinge, y_hinge, 0.0);
    }


    using Hinge = std::optional<std::tuple<double, double>>;

    Hinge te_hinge(FoilHandle const &handle)
    {
        Foil const *foil = handle.get();
        return foil->hasTEFlap() ? Hinge{{foil->TEXHinge(), foil->TEYHinge()}} : std::nullopt;
    }


    Hinge le_hinge(FoilHandle const &handle)
    {
        Foil const *foil = handle.get();
        return foil->hasLEFlap() ? Hinge{{foil->LEXHinge(), foil->LEYHinge()}} : std::nullopt;
    }


    FoilHandle interpolate_foils(FoilHandle const &first, FoilHandle const &second, double fraction,
                                 std::string const &name)
    {
        Foil *foil1 = first.get();
        Foil *foil2 = second.get();
        if(!(fraction >= 0.0 && fraction <= 1.0))
            throw std::invalid_argument("fraction must be in [0, 1] (0: first foil, 1: second foil)");
        // Foil::interpolate blends the camber lines and thickness point by point
        if(foil1->baseCbLine().size() != foil2->baseCbLine().size() ||
           foil1->thickness().size() != foil2->thickness().size())
            throw std::invalid_argument("foils '" + first.name + "' and '" + second.name +
                                        "' have different camber line resolutions and cannot be interpolated");
        if(name.empty() || Objects2d::foilExists(name))
            throw std::invalid_argument(name.empty() ? "foil name must not be empty"
                                                     : "a foil named '" + name + "' already exists");

        auto *foil = new Foil;
        foil::interpolateFoils(foil, foil1, foil2, fraction);
        // interpolateFoils keeps the spline, LE and TE of the copied source foil; without this,
        // a later repanel() would rebuild the source foil instead of the blend
        if(!foil->initGeometry())
        {
            delete foil;
            throw std::runtime_error("interpolating foils '" + first.name + "' and '" + second.name + "' failed");
        }
        // the copy step takes the hinges of one source foil; set them explicitly on the result instead
        foil->setTEFlap(false);
        foil->setLEFlap(false);
        return store_foil(foil, name);
    }


    std::string foil_to_dat(FoilHandle const &handle)
    {
        std::string text;
        if(!handle.get()->exportFoilToDat(text))
            throw std::runtime_error("exporting foil '" + handle.name + "' failed");
        return text;
    }


    void validate_flow(double reynolds, double mach, double ncrit, double xtr_top, double xtr_bot)
    {
        if(!std::isfinite(reynolds) || !(reynolds > 0.0))
            throw std::invalid_argument("reynolds must be finite and > 0");
        if(!(mach >= 0.0 && mach < 1.0))
            throw std::invalid_argument("mach must be in [0, 1)");
        if(!std::isfinite(ncrit) || !(ncrit > 0.0))
            throw std::invalid_argument("ncrit must be finite and > 0");
        if(!(xtr_top >= 0.0 && xtr_top <= 1.0) || !(xtr_bot >= 0.0 && xtr_bot <= 1.0))
            throw std::invalid_argument("forced transition locations must be in [0, 1] (x/c)");
    }


    xfl::enumPolarType foil_polar_type(int type)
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
    PolarHandle make_foil_polar(FoilHandle const &foil_handle, std::string const &name, int type, double reynolds,
                                double alpha, double mach, double ncrit, double xtr_top, double xtr_bot, double flap_angle)
    {
        Foil const *foil = foil_handle.get();
        xfl::enumPolarType const polar_type = foil_polar_type(type);
        if(name.empty())
            throw std::invalid_argument("polar name must not be empty");
        validate_flow(polar_type == xfl::T4POLAR ? 1.0 : reynolds, mach, ncrit, xtr_top, xtr_bot);
        if(!(std::fabs(alpha) <= MAX_ALPHA) || !std::isfinite(flap_angle))
            throw std::invalid_argument("alpha must be in [-90, 90] and flap_angle finite [deg]");
        if(polar_type == xfl::T4POLAR && reynolds != 0.0)
            throw std::invalid_argument("type 4 polars run over the Reynolds number; pass reynolds = 0");
        if(polar_type == xfl::T6POLAR && flap_angle != 0.0)
            throw std::invalid_argument("type 6 polars run over the flap angle; pass flap_angle = 0");
        if(Objects2d::polar(foil, name))
            throw std::invalid_argument("foil '" + foil->name() + "' already has a polar named '" + name + "'");

        double const spec = polar_type == xfl::T4POLAR ? alpha : reynolds;
        Polar *polar = Objects2d::createPolar(foil, polar_type, spec, mach, ncrit, xtr_top, xtr_bot);
        polar->setName(name);
        if(polar_type == xfl::T6POLAR)
            polar->setAoaSpec(alpha);
        polar->setTEFlapAngle(flap_angle);
        Objects2d::insertPolar(polar);
        return {foil->name(), name, g_session};
    }


    PolarHandle make_fixed_speed_polar(FoilHandle const &foil_handle, std::string const &name, double reynolds,
                                       double mach, double ncrit, double xtr_top, double xtr_bot)
    {
        return make_foil_polar(foil_handle, name, 1, reynolds, 0.0, mach, ncrit, xtr_top, xtr_bot, 0.0);
    }


    using PolarData = nb::typed<nb::dict, std::string, Array1d>;

    PolarData polar_data(PolarHandle const &handle)
    {
        Polar const *polar = handle.get();
        PolarData data;
        data["alpha"] = to_numpy(polar->m_Alpha);
        data["cl"] = to_numpy(polar->m_Cl);
        data["cd"] = to_numpy(polar->m_Cd);
        data["cdp"] = to_numpy(polar->m_Cdp);
        data["cm"] = to_numpy(polar->m_Cm);
        data["xtr_top"] = to_numpy(polar->m_XTrTop);
        data["xtr_bot"] = to_numpy(polar->m_XTrBot);
        data["xcp"] = to_numpy(polar->m_XCp);
        data["cpmin"] = to_numpy(polar->m_Cpmn);
        data["hinge_moment"] = to_numpy(polar->m_HMom);
        data["reynolds"] = to_numpy(polar->m_Re);
        data["control"] = to_numpy(polar->m_Control);
        return data;
    }


    std::string polar_export(PolarHandle const &handle)
    {
        std::string text;
        handle.get()->exportToString(text, false, true);
        return text;
    }


    using AnalysisRanges = std::vector<std::tuple<double, double, double>>;

    void validate_ranges(AnalysisRanges const &ranges, Polar const *polar)
    {
        if(ranges.empty())
            throw std::invalid_argument("at least one range is required");
        double points = 0.0;
        for(auto const &[start, end, step] : ranges)
        {
            if(!std::isfinite(start) || !std::isfinite(end) || !std::isfinite(step) || step == 0.0)
                throw std::invalid_argument("range needs finite (start, end, step) with step != 0");
            double range_points = std::floor(std::fabs(end - start) / std::fabs(step)) + 1.0;
            if(polar->isFixedaoaPolar())
            {
                if(!(std::min(start, end) > 0.0) || std::fabs(step) < MIN_REYNOLDS_STEP)
                    throw std::invalid_argument("type 4 polars run over the Reynolds number; range values must be > 0 "
                                                "and the step >= 1");
                range_points = std::floor((std::fabs(end - start) + REYNOLDSPRECISION) / std::fabs(step)) + 1.0;
            }
            if(polar->isControlPolar() && range_points > MAX_FLAP_ANGLES_PER_RANGE)
                throw std::invalid_argument("a type 6 range has at most " + std::to_string(MAX_FLAP_ANGLES_PER_RANGE) +
                                            " flap angles (core limit)");
            points += range_points;
        }
        if(points > MAX_POINTS_PER_RUN)
            throw std::invalid_argument("ranges exceed " + std::to_string(MAX_POINTS_PER_RUN) + " points per run");
    }


    void validate_run(Polar const *polar, Foil const *foil, bool cl_sequence)
    {
        if(!polar->isType123() && !polar->isType4() && !polar->isType6())
            throw std::invalid_argument("polar '" + polar->name() + "' is not a foil polar of type 1, 2, 3, 4 or 6");
        if(cl_sequence && !polar->isType123())
            throw std::invalid_argument("a CL sequence needs a type 1, 2 or 3 polar");
        bool const deflected = polar->isControlPolar() || std::fabs(polar->TEFlapAngle()) > FLAPANGLEPRECISION;
        if(deflected && !foil->hasTEFlap())
            throw std::invalid_argument("foil '" + foil->name() + "' has no trailing-edge flap; call set_te_flap first");
    }


    // log and whether points failed to converge or the core stopped the run early (XFoilTask::hasErrors)
    using XFoilRun = std::tuple<std::string, bool>;

    XFoilRun run_foil_polar(PolarHandle const &polar_handle, AnalysisRanges const &ranges, bool cl_sequence)
    {
        Polar *polar = polar_handle.get();
        Foil *foil = FoilHandle{polar_handle.foil_name, polar_handle.session}.get();
        validate_run(polar, foil, cl_sequence);
        validate_ranges(ranges, polar);

        // ~8 MB of XFoil work arrays: heap, not stack (thread stacks are smaller)
        auto task = std::make_unique<XFoilTask>();
        if(!task->initialize(*foil, polar, false)) // false: results go into the polar, OpPoint objects are discarded
            throw std::runtime_error("XFoil could not be initialised for foil '" + foil->name() + "':\n" + task->log());
        task->setAoAAnalysis(!cl_sequence);
        for(auto const &[start, end, step] : ranges)
            task->appendRange(true, start, end, step);

        {
            AnalysisGuard guard;
            nb::gil_scoped_release release;
            task->run();
        }
        return {task->log(), task->hasErrors()};
    }


    std::string run_xfoil(PolarHandle const &polar_handle, AnalysisRanges const &ranges, bool cl_sequence)
    {
        return std::get<0>(run_foil_polar(polar_handle, ranges, cl_sequence));
    }

} // namespace

void flow5py::reset_session()
{
    ensure_idle();
    globals::deleteObjects();
    ++g_session;
}


NB_MODULE(_core, m)
{
    m.doc() = "Low-level bindings to the flow5 C++ core (one object database per process).";

    nb::class_<FoilHandle>(m, "Foil", "Handle to a foil stored in the process-wide object database.")
            .def_static("naca", &make_naca, nb::arg("digits"), nb::arg("panels") = 100, nb::arg("name") = nb::none(),
                        "Create a NACA 4- or 5-digit foil and store it in the database.")
            .def_static("find", &find_foil, nb::arg("name"), "Handle to an existing foil of the database by name.")
            .def_static("from_dat", &load_dat, nb::arg("path"), nb::arg("name") = nb::none(),
                        "Load a foil from a .dat file (Selig or Lednicer format, either orientation) and store it in the "
                        "database.")
            .def_prop_ro("name", [](FoilHandle const &h)
                         { return h.get()->name(); })
            .def_prop_ro("coordinates", &foil_coordinates, nb::rv_policy::move, "Panel node coordinates as an (n, 2) array of x/c, y/c.")
            .def_prop_ro("max_thickness", [](FoilHandle const &h)
                         { return h.get()->maxThickness(); })
            .def_prop_ro("has_te_flap", [](FoilHandle const &h)
                         { return h.get()->hasTEFlap(); })
            .def("repanel", &repanel_foil, nb::arg("panels"), nb::arg("bunching"),
                 "Redistribute the panel nodes; call before creating polars or planes that use the foil.")
            .def("set_te_flap", &set_te_flap, nb::arg("x_hinge"), nb::arg("y_hinge") = 0.5,
                 "Add a trailing-edge flap hinge (x/c, fraction of thickness). The deflection is set on the polar; "
                 "a wing panel carries a flap only if the foils at both of its ends have one.")
            .def("set_le_flap", &set_le_flap, nb::arg("x_hinge"), nb::arg("y_hinge") = 0.5,
                 "Add a leading-edge flap hinge (x/c, fraction of thickness); used by 2D analyses only, "
                 "3D analyses ignore leading-edge flaps.")
            .def_prop_ro("te_hinge", &te_hinge, "Trailing-edge hinge (x/c, fraction of thickness), None without flap.")
            .def_prop_ro("le_hinge", &le_hinge, "Leading-edge hinge (x/c, fraction of thickness), None without flap.")
            .def_static("interpolate", &interpolate_foils, nb::arg("first"), nb::arg("second"), nb::arg("fraction"),
                        nb::arg("name"),
                        "Create a foil whose camber line and thickness are blended from two foils "
                        "(fraction 0: first, 1: second). The result has no hinges.")
            .def("to_dat", &foil_to_dat, "Foil coordinates in Selig .dat format (name line, then x y per node).")
            .def("properties", [](FoilHandle const &h, bool long_form)
                 { return h.get()->properties(long_form); }, nb::arg("long_form") = false)
            .def("__repr__", [](FoilHandle const &h)
                 { return "<flow5.Foil '" + h.name + "'>"; });

    nb::class_<PolarHandle>(m, "Polar", "Handle to a foil polar stored in the process-wide object database.")
            .def_static("fixed_speed", &make_fixed_speed_polar, nb::arg("foil"), nb::arg("name"), nb::arg("reynolds"),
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
            .def("data", &polar_data, "Polar results as a dict of 1-D numpy arrays, sorted by alpha [deg].")
            .def("export_csv", &polar_export, "Polar header and results in flow5's CSV export format.")
            .def("__repr__", [](PolarHandle const &h)
                 { return "<flow5.Polar '" + h.name + "' of '" + h.foil_name + "'>"; });

    m.def("make_foil_polar", &make_foil_polar, nb::arg("foil"), nb::arg("name"), nb::arg("type"),
          nb::arg("reynolds"), nb::arg("alpha"), nb::arg("mach"), nb::arg("ncrit"), nb::arg("xtr_top"),
          nb::arg("xtr_bot"), nb::arg("flap_angle"),
          "Create a foil polar of type 1, 2, 3, 4 or 6; use flow5.create_foil_polar.");
    m.def("run_xfoil", &run_xfoil, nb::arg("polar"), nb::arg("alpha_ranges"), nb::arg("cl_sequence") = false,
          "Run an XFoil analysis over (start, end, step) ranges of the running variable: alpha [deg] or, with "
          "cl_sequence, CL (types 1-3), Re (type 4), flap angle [deg] (type 6). The sweep direction follows "
          "start->end, step is used as a magnitude (as in the core). Results are stored in the polar. "
          "Releases the GIL while running. Returns the XFoil log.");
    m.def("run_foil_polar", &run_foil_polar, nb::arg("polar"), nb::arg("ranges"), nb::arg("cl_sequence"),
          "As run_xfoil; returns (log, errors), errors: points failed or the core stopped the run early. "
          "Use flow5.run_foil.");
    m.def(
            "foil_names",
            []()
            {
                ensure_idle();
                return Objects2d::foilNames();
            },
            "Names of all foils in the database.");
    bind_geometry(m); // registers Flap, used by Plane
    bind_planes(m);
    bind_analysis(m);
    bind_stability(m);
    bind_project(m);
    m.def("reset", &reset_session, "Delete all objects in the database; existing handles become invalid.");
}
