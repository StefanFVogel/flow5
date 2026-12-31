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

// Python bindings for plane polars of all types (T1-T8) defined without XML, PlaneTask runs and
// their results: aerodynamic coefficients, hinge moments, span distributions and, for type 7,
// stability and control derivatives, state matrices and eigenvalues (issue #5).
// The pythonic polar descriptions live in flow5/analysis.py; this unit receives a plain record.
// Ownership and locking: see session.h.

#include <algorithm>
#include <array>
#include <cmath>
#include <complex>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <tuple>
#include <vector>

#include <nanobind/nanobind.h>
#include <nanobind/stl/complex.h>
#include <nanobind/stl/map.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <anglecontrol.h>
#include <ctrlrange.h>
#include <objects3d.h>
#include <panelanalysis.h>
#include <planeopp.h>
#include <planepolar.h>
#include <planetask.h>
#include <planexfl.h>
#include <spandistribs.h>
#include <stabderivatives.h>
#include <t8opp.h>
#include <wingopp.h>

#include "plane_handles.h"
#include "stability_result.h"
#include "session.h"

namespace flow5py
{

    namespace
    {

        constexpr int MAX_THREADS = 256;
        constexpr int MAX_OPPS_PER_RUN = 200; // each 3D point solves a dense panel system
        // PlanePolar::addPlaneOpPointData merges points closer than this in the polar's running variable;
        // Objects3d::insertPlaneOpp replaces (deletes) stored points closer than 0.0005, which would leave
        // this run's list dangling
        constexpr double OPP_MERGE_TOLERANCE = 1.0e-3;
        constexpr int OPERATING_RANGES = 4; // T6: velocity, alpha, beta, phi
        constexpr int INERTIA_RANGES = 3;   // T6: mass, CoG x, CoG z
        constexpr int STATE_SIZE = 4;
        constexpr int MODE_COUNT = 8;
        constexpr double READBACK_TOLERANCE = 1.0e-12; // relative; values the core derived from the plane again

        using Range = std::tuple<double, double>;
        using Point3 = std::tuple<double, double, double>;

        struct PolarInput
        {
                int type = 1; // 1..8 as in the core's T1POLAR..T8POLAR
                std::string method = "triuniform";
                bool thin_surfaces = true;
                bool viscous = false, viscous_on_the_fly = false, transition_at_hinge = false;
                double ncrit = 9.0, xtr_top = 1.0, xtr_bot = 1.0;
                double velocity = 10.0, alpha = 0.0, beta = 0.0, phi = 0.0; // m/s, deg
                double density = 1.225, kinematic_viscosity = 1.5e-5;       // kg/m3, m2/s
                bool ground_effect = false;
                double ground_height = 0.0;
                std::string reference = "projected"; // projected, planform, custom
                double reference_area = 0.0, reference_span = 0.0, reference_chord = 0.0;
                bool include_other_wing_areas = false;
                bool plane_inertia = true;
                double mass = 0.0;
                Point3 cog{0.0, 0.0, 0.0};
                std::tuple<double, double, double, double> inertia_tensor{0.0, 0.0, 0.0, 0.0}; // Ixx, Iyy, Izz, Ixz
                std::vector<std::vector<double>> flap_angles;                           // [wing][flap]; T7: gains
                std::vector<std::tuple<std::string, std::vector<double>>> avl_controls; // gains over all flaps of the plane
                std::vector<Range> operating_ranges;                                    // T6
                std::vector<Range> inertia_ranges;                                      // T6
                std::vector<std::vector<Range>> angle_ranges;                           // T6: [wing][tilt, flap 1, ...]
        };

        using SpanTable = std::map<std::string, std::vector<double>>;

        struct OppResult
        {
                double alpha, beta, phi, ctrl, velocity, mass;
                double cl, cd, cdi, cdv, cy, croll, cm, cn;
                std::vector<std::vector<double>> flap_moments; // [wing][flap], N.m about the hinge axis
                std::vector<SpanTable> span;                   // per wing
                std::optional<StabilityResult> stability;
        };

        std::map<std::string, xfl::enumAnalysisMethod> const &methodNames()
        {
            static std::map<std::string, xfl::enumAnalysisMethod> const methods{
                    {"vlm1", xfl::VLM1}, {"vlm2", xfl::VLM2}, {"quads", xfl::QUADS}, {"trilinear", xfl::TRILINEAR}, {"triuniform", xfl::TRIUNIFORM}};
            return methods;
        }


        std::map<std::string, xfl::enumRefDimension> const &referenceNames()
        {
            static std::map<std::string, xfl::enumRefDimension> const dims{
                    {"projected", xfl::PROJECTED}, {"planform", xfl::PLANFORM}, {"custom", xfl::CUSTOM}};
            return dims;
        }


        xfl::enumAnalysisMethod analysisMethod(std::string const &method)
        {
            auto const &methods = methodNames();
            auto const it = methods.find(method);
            if(it == methods.end())
                throw std::invalid_argument("method must be one of vlm1, vlm2, quads, trilinear, triuniform");
            return it->second;
        }


        xfl::enumRefDimension referenceDimension(std::string const &reference)
        {
            auto const &dims = referenceNames();
            auto const it = dims.find(reference);
            if(it == dims.end())
                throw std::invalid_argument("reference must be one of projected, planform, custom");
            return it->second;
        }


        void setReference(PlanePolar *pPolar, PlaneXfl const *pPlane, PolarInput const &in)
        {
            pPolar->setReferenceDim(referenceDimension(in.reference));
            pPolar->setIncludeOtherWingAreas(in.include_other_wing_areas);
            if(in.reference == "custom")
            {
                if(!(in.reference_area > 0.0 && in.reference_span > 0.0 && in.reference_chord > 0.0))
                    throw std::invalid_argument("custom reference dimensions must be > 0");
                pPolar->setReferenceArea(in.reference_area);
                pPolar->setReferenceSpanLength(in.reference_span);
                pPolar->setReferenceChordLength(in.reference_chord);
                return;
            }
            // as in the core's script executor (flow5-app/modules/script/xflexecutor.cpp)
            bool const projected = in.reference == "projected";
            pPolar->setReferenceChordLength(pPlane->mac());
            pPolar->setReferenceSpanLength(projected ? pPlane->projectedSpan() : pPlane->planformSpan());
            pPolar->setReferenceArea(projected ? pPlane->projectedArea(in.include_other_wing_areas)
                                               : pPlane->planformArea(in.include_other_wing_areas));
        }


        void setInertia(PlanePolar *pPolar, PlaneXfl const *pPlane, PolarInput const &in)
        {
            pPolar->setAutoInertia(in.plane_inertia);
            if(in.plane_inertia)
            {
                pPolar->retrieveInertia(pPlane);
                return;
            }
            auto const [x, y, z] = in.cog;
            auto const [ixx, iyy, izz, ixz] = in.inertia_tensor;
            if(!(in.mass > 0.0))
                throw std::invalid_argument("an explicit mass must be > 0");
            pPolar->setMass(in.mass);
            pPolar->setCoG({x, y, z});
            pPolar->setInertiaTensor(ixx, iyy, izz, ixz);
        }


        void setFlaps(PlanePolar *pPolar, PlaneXfl const *pPlane, PolarInput const &in)
        {
            pPolar->resizeFlapCtrls(pPlane);
            if(in.flap_angles.size() != std::size_t(pPolar->nFlapCtrls()))
                throw std::invalid_argument("flap_angles needs one list per wing");
            for(int iw = 0; iw < pPolar->nFlapCtrls(); ++iw)
            {
                std::vector<double> const &angles = in.flap_angles[std::size_t(iw)];
                if(int(angles.size()) != pPolar->nFlapCtrls(iw))
                    throw std::invalid_argument("wing " + std::to_string(iw) + " has " +
                                                std::to_string(pPolar->nFlapCtrls(iw)) + " flap(s)");
                for(int i = 0; i < pPolar->nFlapCtrls(iw); ++i)
                    pPolar->setFlapAngleValue(iw, i, angles[std::size_t(i)]);
            }
            for(auto const &[name, gains] : in.avl_controls)
            {
                if(int(gains.size()) != pPlane->nAVLGains())
                    throw std::invalid_argument("control '" + name + "' needs one gain per flap of the plane (" +
                                                std::to_string(pPlane->nAVLGains()) + ")");
                pPolar->addAVLControl(AngleControl(name, gains));
            }
        }


        void setRanges(std::vector<CtrlRange> &target, std::vector<Range> const &ranges, std::size_t count, char const *what)
        {
            if(ranges.size() != count)
                throw std::invalid_argument(std::string(what) + " needs " + std::to_string(count) + " (min, max) ranges");
            for(std::size_t i = 0; i < count; ++i)
                target[i].setRange(std::get<0>(ranges[i]), std::get<1>(ranges[i]));
        }


        void setControlRanges(PlanePolar *pPolar, PlaneXfl const *pPlane, PolarInput const &in)
        {
            pPolar->m_OperatingRange.resize(OPERATING_RANGES);
            pPolar->m_InertiaRange.resize(INERTIA_RANGES);
            setRanges(pPolar->m_OperatingRange, in.operating_ranges, OPERATING_RANGES, "operating_ranges");
            setRanges(pPolar->m_InertiaRange, in.inertia_ranges, INERTIA_RANGES, "inertia_ranges");
            pPolar->resetAngleRanges(pPlane); // names "<wing> Tilt", "<wing> flap n"
            if(in.angle_ranges.size() != pPolar->m_AngleRange.size())
                throw std::invalid_argument("angle_ranges needs one list per wing");
            for(std::size_t iw = 0; iw < in.angle_ranges.size(); ++iw)
                setRanges(pPolar->m_AngleRange[iw], in.angle_ranges[iw], pPolar->m_AngleRange[iw].size(),
                          ("angle_ranges of wing " + std::to_string(iw)).c_str());
        }


        void validatePolarInput(PolarInput const &in)
        {
            if(in.type < 1 || in.type > 8)
                throw std::invalid_argument("polar type must be in [1, 8]");
            for(double v : {in.velocity, in.alpha, in.beta, in.phi, in.density, in.kinematic_viscosity, in.ncrit,
                            in.ground_height, in.mass})
                if(!std::isfinite(v))
                    throw std::invalid_argument("polar parameters must be finite");
            if(!(in.velocity > 0.0) || !(in.density > 0.0) || !(in.kinematic_viscosity > 0.0) || !(in.ncrit > 0.0))
                throw std::invalid_argument("require velocity, density, kinematic_viscosity and ncrit > 0");
            if(!(in.xtr_top >= 0.0 && in.xtr_top <= 1.0) || !(in.xtr_bot >= 0.0 && in.xtr_bot <= 1.0))
                throw std::invalid_argument("forced transition locations must be in [0, 1] (x/c)");
            if(in.ground_effect && !(in.ground_height > 0.0))
                throw std::invalid_argument("ground_height must be > 0 [m]");
            bool const vlm = in.method == "vlm1" || in.method == "vlm2";
            if(vlm && !in.thin_surfaces)
                throw std::invalid_argument("VLM methods need thin surfaces");
        }


        PlanePolarHandle createPlanePolar(PlaneHandle const &planeHandle, std::string const &name, PolarInput const &in)
        {
            PlaneXfl const *pPlane = planeHandle.get();
            validatePolarInput(in);
            if(name.empty() || Objects3d::wPolar(pPlane, name))
                throw std::invalid_argument(name.empty() ? "polar name must not be empty"
                                                         : "plane '" + pPlane->name() + "' already has a polar named '" +
                                                            name + "'");
            if(in.thin_surfaces == planeHandle.m_bThickSurfaces)
                throw std::invalid_argument("thin_surfaces must match the plane mesh (built with thick_surfaces=" +
                                            std::string(planeHandle.m_bThickSurfaces ? "True" : "False") + ")");

            auto pPolar = std::make_unique<PlanePolar>();
            pPolar->setDefaultSpec(pPlane);
            pPolar->setName(name);
            pPolar->setPlaneName(pPlane->name());
            pPolar->setType(xfl::enumPolarType(in.type - 1));
            pPolar->setAnalysisMethod(analysisMethod(in.method));
            pPolar->setThinSurfaces(in.thin_surfaces);
            pPolar->setViscous(in.viscous);
            pPolar->setViscOnTheFly(in.viscous_on_the_fly);
            pPolar->setTransAtHinge(in.transition_at_hinge);
            pPolar->setNCrit(in.ncrit);
            pPolar->setXTrTop(in.xtr_top);
            pPolar->setXTrBot(in.xtr_bot);
            pPolar->setVelocity(in.velocity);
            pPolar->setAlphaSpec(in.alpha);
            pPolar->setBetaSpec(in.beta);
            pPolar->setPhiSpec(in.phi);
            pPolar->setDensity(in.density);
            pPolar->setViscosity(in.kinematic_viscosity);
            pPolar->setGroundEffect(in.ground_effect);
            pPolar->setGroundHeight(in.ground_height);
            setReference(pPolar.get(), pPlane, in);
            setInertia(pPolar.get(), pPlane, in);
            setFlaps(pPolar.get(), pPlane, in);
            if(pPolar->isType6())
            {
                // PlaneTask::setObjects re-reads a T6 polar's inertia ranges from the plane when the inertia is
                // automatic; the plane's values are already copied and planes built here do not change
                pPolar->setAutoInertia(false);
                setControlRanges(pPolar.get(), pPlane, in);
            }
            Objects3d::insertPlanePolar(pPolar.release());
            return {pPlane->name(), name, g_session};
        }


        template <typename Key>
        std::string nameOf(std::map<std::string, Key> const &names, Key key)
        {
            for(auto const &[name, value] : names)
                if(value == key)
                    return name;
            throw std::invalid_argument("no case name for the core enumeration value " + std::to_string(int(key)));
        }


        std::vector<Range> rangesOf(std::vector<CtrlRange> const &ranges)
        {
            std::vector<Range> out;
            for(CtrlRange const &r : ranges)
                out.emplace_back(r.ctrlMin(), r.ctrlMax());
            return out;
        }


        void readFlaps(PlanePolar const *pPolar, PolarInput &in)
        {
            for(int iw = 0; iw < pPolar->nFlapCtrls(); ++iw)
            {
                std::vector<double> angles;
                for(int i = 0; i < pPolar->nFlapCtrls(iw); ++i)
                    angles.push_back(pPolar->flapCtrls(iw).value(i));
                in.flap_angles.push_back(angles);
            }
            for(int ic = 0; ic < pPolar->nAVLCtrls(); ++ic)
            {
                AngleControl const &control = pPolar->AVLCtrl(ic);
                std::vector<double> gains;
                for(int i = 0; i < control.nValues(); ++i)
                    gains.push_back(control.value(i));
                in.avl_controls.emplace_back(control.name(), gains);
            }
        }


        bool same(double a, double b)
        {
            return std::fabs(a - b) <= READBACK_TOLERANCE * std::max({1.0, std::fabs(a), std::fabs(b)});
        }


        /** Reference name as create_plane_polar takes it: "custom" unless the stored values are those setReference derives. */
        std::string referenceInput(PlanePolar const *pPolar, PlaneXfl const *pPlane)
        {
            PolarInput derived;
            derived.reference = nameOf(referenceNames(), pPolar->referenceDim());
            derived.include_other_wing_areas = pPolar->bIncludeOtherWingAreas();
            if(derived.reference == "custom")
                return derived.reference;
            PlanePolar reference;
            setReference(&reference, pPlane, derived);
            bool const derivable = same(reference.referenceArea(), pPolar->referenceArea()) &&
                    same(reference.referenceSpanLength(), pPolar->referenceSpanLength()) &&
                    same(reference.referenceChordLength(), pPolar->referenceChordLength());
            return derivable ? derived.reference : "custom";
        }


        /** True if the polar's mass, CoG and inertia tensor are those of the plane (T6 stores them explicitly). */
        bool hasPlaneInertia(PlanePolar const *pPolar, PlaneXfl const *pPlane)
        {
            if(pPolar->bAutoInertia())
                return true;
            PlanePolar planeValues;
            planeValues.retrieveInertia(pPlane);
            bool const sameCog = same(planeValues.CoG().x, pPolar->CoG().x) && same(planeValues.CoG().y, pPolar->CoG().y) &&
                    same(planeValues.CoG().z, pPolar->CoG().z);
            bool const sameTensor = same(planeValues.Ixx(), pPolar->Ixx()) && same(planeValues.Iyy(), pPolar->Iyy()) &&
                    same(planeValues.Izz(), pPolar->Izz()) && same(planeValues.Ixz(), pPolar->Ixz());
            return pPolar->isType6() && same(planeValues.mass(), pPolar->mass()) && sameCog && sameTensor;
        }


        /** The definition of a plane polar as the record create_plane_polar takes (case export). */
        PolarInput planePolarInput(PlanePolarHandle const &handle)
        {
            PlanePolar const *pPolar = handle.get();
            auto const *pPlane = dynamic_cast<PlaneXfl const *>(Objects3d::plane(handle.m_PlaneName));
            if(!pPlane)
                throw std::invalid_argument("plane '" + handle.m_PlaneName + "' is not built from wings");
            PolarInput in;
            in.type = int(pPolar->type()) + 1;
            in.method = nameOf(methodNames(), pPolar->analysisMethod());
            in.thin_surfaces = pPolar->bThinSurfaces();
            in.viscous = pPolar->isViscous();
            in.viscous_on_the_fly = pPolar->isViscOnTheFly();
            in.transition_at_hinge = pPolar->bTransAtHinge();
            in.ncrit = pPolar->NCrit();
            in.xtr_top = pPolar->XTrTop();
            in.xtr_bot = pPolar->XTrBot();
            in.velocity = pPolar->velocity();
            in.alpha = pPolar->alphaSpec();
            in.beta = pPolar->betaSpec();
            in.phi = pPolar->phi();
            in.density = pPolar->density();
            in.kinematic_viscosity = pPolar->viscosity();
            in.ground_effect = pPolar->bGroundEffect();
            in.ground_height = pPolar->groundHeight();
            in.reference = referenceInput(pPolar, pPlane);
            in.reference_area = pPolar->referenceArea();
            in.reference_span = pPolar->referenceSpanLength();
            in.reference_chord = pPolar->referenceChordLength();
            in.include_other_wing_areas = pPolar->bIncludeOtherWingAreas();
            in.plane_inertia = hasPlaneInertia(pPolar, pPlane);
            in.mass = pPolar->mass();
            in.cog = {pPolar->CoG().x, pPolar->CoG().y, pPolar->CoG().z};
            in.inertia_tensor = {pPolar->Ixx(), pPolar->Iyy(), pPolar->Izz(), pPolar->Ixz()};
            readFlaps(pPolar, in);
            if(pPolar->isType6())
            {
                in.operating_ranges = rangesOf(pPolar->m_OperatingRange);
                in.inertia_ranges = rangesOf(pPolar->m_InertiaRange);
                for(std::vector<CtrlRange> const &wing : pPolar->m_AngleRange)
                    in.angle_ranges.push_back(rangesOf(wing));
            }
            return in;
        }


        char const *runningVariable(PlanePolar const *pPolar)
        {
            if(pPolar->isType4())
                return "velocities";
            if(pPolar->isType5())
                return "sideslip angles";
            if(pPolar->isType6() || pPolar->isType7())
                return "control values";
            return "angles of attack";
        }


        void validateValues(PlanePolar const *pPolar, std::vector<double> const &values)
        {
            std::string const what = runningVariable(pPolar);
            if(values.empty() || values.size() > std::size_t(MAX_OPPS_PER_RUN))
                throw std::invalid_argument("pass 1 to " + std::to_string(MAX_OPPS_PER_RUN) + " " + what);
            if(!std::all_of(values.begin(), values.end(), [](double v)
                            { return std::isfinite(v); }))
                throw std::invalid_argument(what + " must be finite");
            if(pPolar->isType4() && !std::all_of(values.begin(), values.end(), [](double v)
                                                 { return v > 0.0; }))
                throw std::invalid_argument("velocities must be > 0");
            std::vector<double> sorted(values);
            std::sort(sorted.begin(), sorted.end());
            if(std::adjacent_find(sorted.begin(), sorted.end(),
                                  [](double a, double b)
                                  { return b - a < OPP_MERGE_TOLERANCE; }) != sorted.end())
                throw std::invalid_argument(what + " must differ by at least " + std::to_string(OPP_MERGE_TOLERANCE));
        }


        std::vector<T8Opp> t8Points(std::vector<Point3> const &points)
        {
            if(points.empty() || points.size() > std::size_t(MAX_OPPS_PER_RUN))
                throw std::invalid_argument("pass 1 to " + std::to_string(MAX_OPPS_PER_RUN) + " (alpha, beta, velocity) points");
            std::vector<T8Opp> opps;
            for(auto const &[alpha, beta, velocity] : points)
            {
                if(!std::isfinite(alpha) || !std::isfinite(beta) || !std::isfinite(velocity) || !(velocity > 0.0))
                    throw std::invalid_argument("points need finite alpha, beta [deg] and velocity > 0 [m/s]");
                opps.push_back({true, alpha, beta, velocity});
            }
            // pairwise: Objects3d::insertPlaneOpp replaces a stored T8 point that is close in all three values,
            // which would free a point of this run's list; sorting would not bring all such pairs next to each other
            for(std::size_t i = 0; i < points.size(); ++i)
                for(std::size_t j = i + 1; j < points.size(); ++j)
                    if(std::fabs(std::get<0>(points[i]) - std::get<0>(points[j])) < OPP_MERGE_TOLERANCE &&
                       std::fabs(std::get<1>(points[i]) - std::get<1>(points[j])) < OPP_MERGE_TOLERANCE &&
                       std::fabs(std::get<2>(points[i]) - std::get<2>(points[j])) < OPP_MERGE_TOLERANCE)
                        throw std::invalid_argument("points must differ by at least " + std::to_string(OPP_MERGE_TOLERANCE) +
                                                    " in alpha, beta or velocity");
            return opps;
        }


        SpanTable spanTable(SpanDistribs const &d)
        {
            return {{"y", d.m_StripPos}, {"chord", d.m_Chord}, {"cl", d.m_Cl}, {"cd_induced", d.m_ICd}, {"cd_viscous", d.m_PCd}, {"reynolds", d.m_Re}, {"cm_c4", d.m_CmC4}, {"xcp", d.m_XCPSpanAbs}, {"induced_angle", d.m_Ai}, {"bending_moment", d.m_BendingMoment}};
        }


        std::vector<std::vector<double>> matrix(double const (&m)[STATE_SIZE][STATE_SIZE])
        {
            std::vector<std::vector<double>> rows;
            for(auto const &row : m)
                rows.emplace_back(row, row + STATE_SIZE);
            return rows;
        }


        std::map<std::string, double> stabilityDerivatives(StabDerivatives const &sd)
        {
            return {{"Xu", sd.Xu}, {"Xw", sd.Xw}, {"Zu", sd.Zu}, {"Zw", sd.Zw}, {"Xq", sd.Xq}, {"Zq", sd.Zq}, {"Mu", sd.Mu}, {"Mw", sd.Mw}, {"Mq", sd.Mq}, {"Yv", sd.Yv}, {"Yp", sd.Yp}, {"Yr", sd.Yr}, {"Lv", sd.Lv}, {"Lp", sd.Lp}, {"Lr", sd.Lr}, {"Nv", sd.Nv}, {"Np", sd.Np}, {"Nr", sd.Nr}, {"CXu", sd.CXu}, {"CZu", sd.CZu}, {"Cmu", sd.Cmu}, {"CXa", sd.CXa}, {"CZa", sd.CZa}, {"Cma", sd.Cma}, {"CXq", sd.CXq}, {"CZq", sd.CZq}, {"Cmq", sd.Cmq}, {"CYb", sd.CYb}, {"CYp", sd.CYp}, {"CYr", sd.CYr}, {"Clb", sd.Clb}, {"Clp", sd.Clp}, {"Clr", sd.Clr}, {"Cnb", sd.Cnb}, {"Cnp", sd.Cnp}, {"Cnr", sd.Cnr}};
        }


        double atOrZero(std::vector<double> const &values, std::size_t i)
        {
            return i < values.size() ? values[i] : 0.0;
        }


        StabilityResult stabilityResult(PlaneOpp const &opp)
        {
            StabDerivatives const &sd = opp.m_SD;
            StabilityResult result;
            result.derivatives = stabilityDerivatives(sd);
            result.control_names = sd.ControlNames;
            for(std::size_t ic = 0; ic < sd.ControlNames.size(); ++ic)
                result.control_derivatives.push_back(
                        {{"Xde", atOrZero(sd.Xde, ic)}, {"Yde", atOrZero(sd.Yde, ic)}, {"Zde", atOrZero(sd.Zde, ic)}, {"Lde", atOrZero(sd.Lde, ic)}, {"Mde", atOrZero(sd.Mde, ic)}, {"Nde", atOrZero(sd.Nde, ic)}, {"CXe", atOrZero(sd.CXe, ic)}, {"CYe", atOrZero(sd.CYe, ic)}, {"CZe", atOrZero(sd.CZe, ic)}, {"CLe", atOrZero(sd.CLe, ic)}, {"CMe", atOrZero(sd.CMe, ic)}, {"CNe", atOrZero(sd.CNe, ic)}});
            for(int i = 0; i < MODE_COUNT; ++i)
            {
                result.eigenvalues.push_back(opp.eigValue(i));
                result.eigenvectors.emplace_back(opp.m_EigenVector[i], opp.m_EigenVector[i] + STATE_SIZE);
            }
            result.a_long = matrix(opp.m_ALong);
            result.a_lat = matrix(opp.m_ALat);
            result.b_long = opp.m_BLong;
            result.b_lat = opp.m_BLat;
            result.neutral_point_x = sd.XNP;
            result.velocity = opp.QInf();
            return result;
        }


        OppResult oppResult(PlaneOpp const &opp)
        {
            AeroForces const &af = opp.aeroForces();
            OppResult result{opp.alpha(), opp.beta(), opp.phi(), opp.ctrl(), opp.QInf(), opp.mass(), af.CL(), af.CD(), af.CDi(), af.CDv(), af.CSide(), af.Cli(), af.Cm(), af.Cn(), {}, {}, std::nullopt};
            for(int iw = 0; iw < opp.nWOpps(); ++iw)
            {
                result.flap_moments.push_back(opp.WOpp(iw).m_FlapMoment);
                result.span.push_back(spanTable(opp.WOpp(iw).spanResults()));
            }
            if(opp.isType7())
                result.stability = stabilityResult(opp);
            return result;
        }


        PlanePolar *runnablePolar(PlaneHandle const &planeHandle, PlanePolarHandle const &polarHandle, int maxThreads)
        {
            PlanePolar *pPolar = polarHandle.get();
            if(polarHandle.m_PlaneName != planeHandle.m_Name)
                throw std::invalid_argument("polar '" + polarHandle.m_Name + "' belongs to plane '" + polarHandle.m_PlaneName +
                                            "'");
            if(pPolar->bThinSurfaces() == planeHandle.m_bThickSurfaces)
                throw std::invalid_argument(std::string("the polar uses ") + (pPolar->bThinSurfaces() ? "thin" : "thick") +
                                            " surfaces, but the plane mesh was built for the other kind (thick_surfaces)");
            if(maxThreads < 1 || maxThreads > MAX_THREADS)
                throw std::invalid_argument("max_threads must be in [1, " + std::to_string(MAX_THREADS) + "]");
            return pPolar;
        }


        /** Keeps the run log that the core only queues for the GUI or prints to stdout (issue #24). */
        class LoggedPlaneTask : public PlaneTask
        {
            public:
                void traceStdLog(std::string const &str) override
                {
                    std::lock_guard<std::mutex> lock(m_logMutex);
                    m_log += str;
                }

                std::string log() const
                {
                    std::lock_guard<std::mutex> lock(m_logMutex);
                    return m_log;
                }

            private:
                mutable std::mutex m_logMutex;
                std::string m_log;
        };

        // operating points and the core's log of the run
        using PlaneRun = std::tuple<std::vector<OppResult>, std::string>;

        PlaneRun execute(PlaneXfl *pPlane, PlanePolar *pPolar, LoggedPlaneTask &task, int maxThreads)
        {
            task.outputToStdIO(false);
            task.setKeepOpps(true); // hinge moments, span results and derivatives are only in the operating points
            task.setObjects(pPlane, pPolar);
            task.setComputeDerivatives(false);
            PanelAnalysis::setMaxThreadCount(maxThreads);
            {
                AnalysisGuard guard;
                nb::gil_scoped_release release;
                task.run();
            }
            std::vector<OppResult> results;
            for(PlaneOpp const *pOpp : task.planeOppList())
                results.push_back(oppResult(*pOpp));
            for(PlaneOpp *pOpp : task.planeOppList()) // copied out: free the per-panel data now, not at reset()
                Objects3d::deletePlaneOpp(pOpp);
            return {results, task.log()};
        }


        PlaneRun runPlaneLogged(PlaneHandle const &planeHandle, PlanePolarHandle const &polarHandle,
                                std::vector<double> const &values, int maxThreads)
        {
            PlaneXfl *pPlane = planeHandle.get();
            PlanePolar *pPolar = runnablePolar(planeHandle, polarHandle, maxThreads);
            if(pPolar->isType8())
                throw std::invalid_argument("type 8 polars take (alpha, beta, velocity) points: use run_plane_points");
            validateValues(pPolar, values);

            auto pTask = std::make_unique<LoggedPlaneTask>();
            if(pPolar->isType6())
                pTask->setCtrlOppList(values);
            else if(pPolar->isType7())
                pTask->setStabOppList(values);
            else
                pTask->setOppList(values);
            return execute(pPlane, pPolar, *pTask, maxThreads);
        }


        PlaneRun runPlanePointsLogged(PlaneHandle const &planeHandle, PlanePolarHandle const &polarHandle,
                                      std::vector<Point3> const &points, int maxThreads)
        {
            PlaneXfl *pPlane = planeHandle.get();
            PlanePolar *pPolar = runnablePolar(planeHandle, polarHandle, maxThreads);
            if(!pPolar->isType8())
                throw std::invalid_argument("run_plane_points needs a type 8 polar");
            auto pTask = std::make_unique<LoggedPlaneTask>();
            pTask->setT8OppList(t8Points(points));
            return execute(pPlane, pPolar, *pTask, maxThreads);
        }


        std::vector<OppResult> runPlane(PlaneHandle const &planeHandle, PlanePolarHandle const &polarHandle,
                                        std::vector<double> const &values, int maxThreads)
        {
            return std::get<0>(runPlaneLogged(planeHandle, polarHandle, values, maxThreads));
        }


        std::vector<OppResult> runPlanePoints(PlaneHandle const &planeHandle, PlanePolarHandle const &polarHandle,
                                              std::vector<Point3> const &points, int maxThreads)
        {
            return std::get<0>(runPlanePointsLogged(planeHandle, polarHandle, points, maxThreads));
        }


        using SpanData = nb::typed<nb::dict, std::string, Array1d>;

        std::vector<SpanData> spanData(OppResult const &r)
        {
            std::vector<SpanData> wings;
            for(SpanTable const &table : r.span)
            {
                SpanData data;
                for(auto const &[key, values] : table)
                    data[nb::str(key.c_str())] = toNumpy(values);
                wings.push_back(std::move(data));
            }
            return wings;
        }

    } // namespace


    void bindAnalysis(nb::module_ &m)
    {
        nb::class_<PolarInput>(m, "PolarInput", "Plain plane polar record for create_plane_polar (use flow5.analysis).")
                .def(nb::init<>())
                .def_rw("type", &PolarInput::type)
                .def_rw("method", &PolarInput::method)
                .def_rw("thin_surfaces", &PolarInput::thin_surfaces)
                .def_rw("viscous", &PolarInput::viscous)
                .def_rw("viscous_on_the_fly", &PolarInput::viscous_on_the_fly)
                .def_rw("transition_at_hinge", &PolarInput::transition_at_hinge)
                .def_rw("ncrit", &PolarInput::ncrit)
                .def_rw("xtr_top", &PolarInput::xtr_top)
                .def_rw("xtr_bot", &PolarInput::xtr_bot)
                .def_rw("velocity", &PolarInput::velocity)
                .def_rw("alpha", &PolarInput::alpha)
                .def_rw("beta", &PolarInput::beta)
                .def_rw("phi", &PolarInput::phi)
                .def_rw("density", &PolarInput::density)
                .def_rw("kinematic_viscosity", &PolarInput::kinematic_viscosity)
                .def_rw("ground_effect", &PolarInput::ground_effect)
                .def_rw("ground_height", &PolarInput::ground_height)
                .def_rw("reference", &PolarInput::reference)
                .def_rw("reference_area", &PolarInput::reference_area)
                .def_rw("reference_span", &PolarInput::reference_span)
                .def_rw("reference_chord", &PolarInput::reference_chord)
                .def_rw("include_other_wing_areas", &PolarInput::include_other_wing_areas)
                .def_rw("plane_inertia", &PolarInput::plane_inertia)
                .def_rw("mass", &PolarInput::mass)
                .def_rw("cog", &PolarInput::cog)
                .def_rw("inertia_tensor", &PolarInput::inertia_tensor)
                .def_rw("flap_angles", &PolarInput::flap_angles)
                .def_rw("avl_controls", &PolarInput::avl_controls)
                .def_rw("operating_ranges", &PolarInput::operating_ranges)
                .def_rw("inertia_ranges", &PolarInput::inertia_ranges)
                .def_rw("angle_ranges", &PolarInput::angle_ranges);

        nb::class_<StabilityResult>(m, "StabilityResult",
                                    "Type 7 results: derivatives (SI), state matrices and modes of the trimmed point.")
                .def_ro("derivatives", &StabilityResult::derivatives,
                        "Dimensional (Xu ... Nr) and non-dimensional (CXu ... Cnr) stability derivatives.")
                .def_ro("control_names", &StabilityResult::control_names)
                .def_ro("control_derivatives", &StabilityResult::control_derivatives,
                        "Per AVL control: dimensional Xde ... Nde [per control unit] and non-dimensional CXe ... CNe.")
                .def_ro("eigenvalues", &StabilityResult::eigenvalues, "4 longitudinal, then 4 lateral modes [1/s].")
                .def_ro("eigenvectors", &StabilityResult::eigenvectors, "Per mode: (u, w, q, theta) or (v, p, r, phi).")
                .def_ro("a_long", &StabilityResult::a_long, "Longitudinal state matrix for (u, w, q, theta).")
                .def_ro("a_lat", &StabilityResult::a_lat, "Lateral state matrix for (v, p, r, phi).")
                .def_ro("b_long", &StabilityResult::b_long, "Longitudinal control vectors, one per AVL control.")
                .def_ro("b_lat", &StabilityResult::b_lat, "Lateral control vectors, one per AVL control.")
                .def_ro("neutral_point_x", &StabilityResult::neutral_point_x, "Neutral point x position [m].")
                .def_ro("velocity", &StabilityResult::velocity, "Trimmed velocity [m/s] of the point.");

        nb::class_<OppResult>(m, "PlaneOpp", "Results of one plane operating point (SI units, angles in deg).")
                .def_ro("alpha", &OppResult::alpha)
                .def_ro("beta", &OppResult::beta, "Sideslip [deg]; type 6 points store the opposite sign of the range (core).")
                .def_ro("phi", &OppResult::phi)
                .def_ro("ctrl", &OppResult::ctrl, "Control value (T6: range parameter, T7: control variable).")
                .def_ro("velocity", &OppResult::velocity, "Freestream speed [m/s].")
                .def_ro("mass", &OppResult::mass, "Mass of the operating point [kg].")
                .def_ro("cl", &OppResult::cl)
                .def_ro("cd", &OppResult::cd)
                .def_ro("cd_induced", &OppResult::cdi)
                .def_ro("cd_viscous", &OppResult::cdv)
                .def_ro("cy", &OppResult::cy, "Side force coefficient.")
                .def_ro("croll", &OppResult::croll, "Rolling moment coefficient (inviscid).")
                .def_ro("cm", &OppResult::cm)
                .def_ro("cn", &OppResult::cn, "Yawing moment coefficient.")
                .def_ro("flap_moments", &OppResult::flap_moments,
                        "Hinge moments [N.m] per wing and flap (left to right tip); > 0 pushes the trailing edge down.")
                .def_prop_ro("span", &spanData,
                             "Span distributions per wing as dicts of numpy arrays (y [m], chord, cl, cd_induced, ...).")
                .def_ro("stability", &OppResult::stability, "Type 7 stability results, None for other types.")
                .def("__repr__", [](OppResult const &r)
                     { return "<flow5.PlaneOpp alpha=" + std::to_string(r.alpha) + " cl=" + std::to_string(r.cl) + ">"; });

        m.def("plane_polar_input", &planePolarInput, nb::arg("polar"),
              "Definition of a plane polar as the record create_plane_polar takes (case export); T7 flap_angles are gains.");

        m.def("create_plane_polar", &createPlanePolar, nb::arg("plane"), nb::arg("name"), nb::arg("spec"),
              "Create a plane polar of any type from a plain record. Prefer flow5.create_polar.");
        m.def("run_plane", &runPlane, nb::arg("plane"), nb::arg("polar"), nb::arg("values"), nb::arg("max_threads") = 1,
              "Run a plane analysis. values are the polar's running variable: alpha [deg] for types 1-3, velocity "
              "[m/s] for type 4, beta [deg] for type 5, the range parameter for type 6, the control value for type 7. "
              "Results are stored in the polar and returned per operating point; points that fail are missing. "
              "Releases the GIL while running.");
        m.def("run_plane_points", &runPlanePoints, nb::arg("plane"), nb::arg("polar"), nb::arg("points"),
              nb::arg("max_threads") = 1,
              "Run a type 8 plane analysis at (alpha [deg], beta [deg], velocity [m/s]) points. Releases the GIL.");
        m.def("run_plane_logged", &runPlaneLogged, nb::arg("plane"), nb::arg("polar"), nb::arg("values"),
              nb::arg("max_threads") = 1, "As run_plane; returns (points, log), log: the core's log of the run. Use flow5.run.");
        m.def("run_plane_points_logged", &runPlanePointsLogged, nb::arg("plane"), nb::arg("polar"), nb::arg("points"),
              nb::arg("max_threads") = 1, "As run_plane_points; returns (points, log). Use flow5.run_points.");
    }

} // namespace flow5py
