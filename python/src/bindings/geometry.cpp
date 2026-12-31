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

// Python bindings for building planes from wing and section definitions (issue #5) and for
// querying their flaps. The pythonic description objects live in flow5/geometry.py; this unit
// receives plain input records and calls the core's own builders (PlaneXfl, WingXfl, WingSection).
// Ownership and locking: see session.h.

#include <algorithm>
#include <cmath>
#include <map>
#include <memory>
#include <string>
#include <tuple>
#include <vector>

#include <nanobind/nanobind.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <mathelem.h>
#include <objects3d.h>
#include <planexfl.h>
#include <pointmass.h>
#include <surface.h>
#include <wingsection.h>
#include <wingxfl.h>

#include "geometry_inputs.h"
#include "plane_handles.h"
#include "session.h"

namespace flow5py
{

    namespace
    {

        constexpr int MAX_PANELS_PER_DIRECTION = 200; // per section strip; the dense panel solve limits the total anyway
        constexpr int MAX_TIP_STRIPS = 20;
        constexpr int MAX_WINGS = 16;
        constexpr int MAX_SECTIONS = 100;

        struct SectionInput
        {
                double y = 0.0, chord = 0.0, offset = 0.0, dihedral = 0.0, twist = 0.0; // m, deg
                int nx = 0, ny = 0;
                std::string x_distribution, y_distribution; // core names, e.g. "TANH", "UNIFORM"
                std::string left_foil, right_foil;
        };

        struct WingInput
        {
                std::string name;
                std::string type; // "main", "elevator", "fin", "other"
                Point3 position{0.0, 0.0, 0.0};
                double rx = 0.0, ry = 0.0; // deg
                bool symmetric = true, two_sided = true, closed_inner_side = false;
                int tip_strips = 1;
                double structural_mass = 0.0;
                std::vector<SectionInput> sections;
                std::vector<PointMassInput> point_masses;
        };

        bool finite(std::initializer_list<double> values)
        {
            return std::all_of(values.begin(), values.end(), [](double v)
                               { return std::isfinite(v); });
        }


        std::map<std::string, xfl::enumType> const &wingTypes()
        {
            static std::map<std::string, xfl::enumType> const types{
                    {"main", xfl::Main}, {"elevator", xfl::Elevator}, {"fin", xfl::Fin}, {"other", xfl::OtherWing}};
            return types;
        }


        xfl::enumType wingType(std::string const &type)
        {
            auto const &types = wingTypes();
            auto const it = types.find(type);
            if(it == types.end())
                throw std::invalid_argument("wing type must be one of main, elevator, fin, other (got '" + type + "')");
            return it->second;
        }


        xfl::enumDistribution distribution(std::string const &name)
        {
            std::vector<std::string> const names = xfl::distributionTypes();
            if(std::find(names.begin(), names.end(), name) == names.end())
                throw std::invalid_argument("unknown panel distribution '" + name + "'");
            return xfl::distributionType(name);
        }


        void validateSections(WingInput const &wing)
        {
            std::string const where = "wing '" + wing.name + "': ";
            if(wing.sections.size() < 2 || wing.sections.size() > std::size_t(MAX_SECTIONS))
                throw std::invalid_argument(where + "needs 2 to " + std::to_string(MAX_SECTIONS) + " sections");
            for(std::size_t i = 0; i < wing.sections.size(); ++i)
            {
                SectionInput const &s = wing.sections[i];
                if(!finite({s.y, s.chord, s.offset, s.dihedral, s.twist}) || !(s.chord > 0.0) || s.y < 0.0)
                    throw std::invalid_argument(where + "section " + std::to_string(i) +
                                                " needs finite values, chord > 0 and y >= 0");
                // the core drops strips shorter than this and crashes when a fin has none left
                if(i > 0 && !(s.y - wing.sections[i - 1].y > WingXfl::minSurfaceLength()))
                    throw std::invalid_argument(where + "section y positions must increase from root to tip by more than " +
                                                std::to_string(WingXfl::minSurfaceLength()) + " m");
                if(s.nx < 1 || s.nx > MAX_PANELS_PER_DIRECTION || s.ny < 1 || s.ny > MAX_PANELS_PER_DIRECTION)
                    throw std::invalid_argument(where + "nx and ny must be in [1, " +
                                                std::to_string(MAX_PANELS_PER_DIRECTION) + "]");
                if(s.left_foil.empty() || s.right_foil.empty())
                    throw std::invalid_argument(where + "section " + std::to_string(i) + " needs foil names");
                // a symmetric wing uses the right foils for both halves in the core's foil checks
                if(wing.symmetric && s.left_foil != s.right_foil)
                    throw std::invalid_argument(where + "a symmetric wing needs the same foil on both sides (section " +
                                                std::to_string(i) + ")");
            }
            if(wing.sections.front().y != 0.0)
                throw std::invalid_argument(where + "the root section must be at y = 0");
        }


        void validateWing(WingInput const &wing)
        {
            auto const [x, y, z] = wing.position;
            if(wing.name.empty())
                throw std::invalid_argument("wing name must not be empty");
            if(!finite({x, y, z, wing.rx, wing.ry, wing.structural_mass}) || wing.structural_mass < 0.0)
                throw std::invalid_argument("wing '" + wing.name + "': position and angles must be finite, mass >= 0");
            if(wing.tip_strips < 1 || wing.tip_strips > MAX_TIP_STRIPS)
                throw std::invalid_argument("wing '" + wing.name + "': tip_strips must be in [1, " +
                                            std::to_string(MAX_TIP_STRIPS) + "]");
            validateSections(wing);
        }


        void fillWing(PlaneXfl *pPlane, int iw, WingInput const &input)
        {
            WingXfl *pWing = pPlane->wing(iw);
            pWing->setName(input.name);
            pWing->setWingType(wingType(input.type));
            pWing->setSymmetric(input.symmetric);
            pWing->setTwoSided(input.two_sided);
            pWing->setClosedInnerSide(input.closed_inner_side);
            pWing->setNTipStrips(input.tip_strips);
            pWing->clearSections();
            for(SectionInput const &s : input.sections)
            {
                WingSection section;
                section.setYPosition(s.y);
                section.setChord(s.chord);
                section.setXOffset(s.offset);
                section.setDihedral(s.dihedral);
                section.setTwist(s.twist);
                section.setNX(s.nx);
                section.setNY(s.ny);
                section.setXDistType(distribution(s.x_distribution));
                section.setYDistType(distribution(s.y_distribution));
                section.setFoilNames(s.left_foil, s.right_foil);
                pWing->appendSection(section);
            }
            pWing->inertia().setStructuralMass(input.structural_mass);
            for(PointMassInput const &pm : input.point_masses)
                pWing->inertia().appendPointMass(pointMass(pm));
            auto const [x, y, z] = input.position;
            pPlane->setWingPosition(iw, x, y, z);
            pPlane->setRxAngle(iw, input.rx);
            pPlane->setRyAngle(iw, input.ry);
        }


        PlaneHandle buildPlane(std::string const &name, std::vector<WingInput> const &wings,
                               std::vector<PointMassInput> const &pointMasses, bool bThickSurfaces,
                               std::optional<FuseInput> const &fuse)
        {
            ensureIdle();
            if(name.empty() || Objects3d::plane(name))
                throw std::invalid_argument(name.empty() ? "plane name must not be empty"
                                                         : "a plane named '" + name + "' already exists");
            if(wings.empty() || wings.size() > std::size_t(MAX_WINGS))
                throw std::invalid_argument("a plane needs 1 to " + std::to_string(MAX_WINGS) + " wings");
            for(WingInput const &wing : wings)
                validateWing(wing);

            auto pPlane = std::make_unique<PlaneXfl>();
            pPlane->setName(name);
            for(std::size_t iw = 0; iw < wings.size(); ++iw)
            {
                pPlane->addWing(wingType(wings[iw].type));
                fillWing(pPlane.get(), int(iw), wings[iw]);
            }
            for(PointMassInput const &pm : pointMasses)
                pPlane->appendPointMass(pointMass(pm));
            if(fuse)
                addFuse(pPlane.get(), *fuse);
            ensureUniqueWingNames(pPlane.get());
            ensureFoilsExist(pPlane.get());
            return storePlane(pPlane.release(), bThickSurfaces);
        }


        std::string wingTypeName(xfl::enumType type)
        {
            for(auto const &[name, value] : wingTypes())
                if(value == type)
                    return name;
            throw std::runtime_error("unknown wing type " + std::to_string(int(type)));
        }


        SectionInput sectionInput(WingSection const &section)
        {
            SectionInput s;
            s.y = section.yPosition();
            s.chord = section.chord();
            s.offset = section.offset();
            s.dihedral = section.dihedral();
            s.twist = section.twist();
            s.nx = section.nXPanels();
            s.ny = section.nYPanels();
            s.x_distribution = xfl::distributionType(section.xDistType());
            s.y_distribution = xfl::distributionType(section.yDistType());
            s.left_foil = section.leftFoilName();
            s.right_foil = section.rightFoilName();
            return s;
        }


        WingInput wingInput(PlaneXfl const *pPlane, int iw)
        {
            WingXfl const *pWing = pPlane->wingAt(iw);
            WingInput w;
            w.name = pWing->name();
            w.type = wingTypeName(pWing->wingType());
            Vector3d const &le = pPlane->wingPosition(iw);
            w.position = {le.x, le.y, le.z};
            w.rx = pPlane->rxAngle(iw);
            w.ry = pPlane->ryAngle(iw);
            w.symmetric = pWing->isSymmetric();
            w.two_sided = pWing->isTwoSided();
            w.closed_inner_side = pWing->isClosedInnerSide();
            w.tip_strips = pWing->nTipStrips();
            w.structural_mass = pWing->inertia().structuralMass();
            for(int is = 0; is < pWing->nSections(); ++is)
                w.sections.push_back(sectionInput(pWing->section(is)));
            for(PointMass const &pm : pWing->inertia().pointMasses())
                w.point_masses.push_back(pointMassInput(pm));
            return w;
        }


        /** The plane as build_plane records (inverse of build_plane); only NURBS fuselages have such a form. */
        std::tuple<std::vector<WingInput>, std::vector<PointMassInput>, std::optional<FuseInput>> planeInputs(PlaneHandle const &handle)
        {
            PlaneXfl const *pPlane = handle.get();
            std::optional<FuseInput> fuse = fuseInput(pPlane);
            std::vector<WingInput> wings;
            for(int iw = 0; iw < pPlane->nWings(); ++iw)
                wings.push_back(wingInput(pPlane, iw));
            std::vector<PointMassInput> masses;
            for(PointMass const &pm : pPlane->pointMassList())
                masses.push_back(pointMassInput(pm));
            return {wings, masses, fuse};
        }


        std::string surfaceSide(WingXfl const &wing, Surface const &surface)
        {
            // the core marks all surfaces of a single-sided wing (e.g. a fin) as left
            if(!wing.isTwoSided())
                return "single";
            return surface.isLeftSurf() ? "left" : "right";
        }

    } // namespace


    /** Flaps in the core's order: per wing from the left to the right tip, named as PlaneXfl::flapName(). */
    std::vector<FlapInfo> planeFlaps(PlaneHandle const &handle)
    {
        PlaneXfl const *pPlane = handle.get();
        std::vector<FlapInfo> flaps;
        int global = 0;
        for(int iw = 0; iw < pPlane->nWings(); ++iw)
        {
            WingXfl const *pWing = pPlane->wingAt(iw);
            int index = 0;
            for(int is = 0; is < pWing->nSurfaces(); ++is)
            {
                Surface const &surface = pWing->surfaceAt(is);
                if(!surface.hasTEFlap())
                    continue;
                flaps.push_back({iw, index++, pPlane->flapName(global++), surfaceSide(*pWing, surface)});
            }
            if(index != pWing->nFlaps())
                throw std::runtime_error("wing '" + pWing->name() + "': flap surfaces do not match the flap count");
        }
        return flaps;
    }


    std::vector<std::string> planeWingNames(PlaneHandle const &handle)
    {
        PlaneXfl const *pPlane = handle.get();
        std::vector<std::string> names;
        for(int iw = 0; iw < pPlane->nWings(); ++iw)
            names.push_back(pPlane->wingAt(iw)->name());
        return names;
    }


    void bindGeometry(nb::module_ &m)
    {
        nb::class_<SectionInput>(m, "SectionInput", "Plain wing section record for build_plane (use flow5.Section).")
                .def(nb::init<>())
                .def_rw("y", &SectionInput::y)
                .def_rw("chord", &SectionInput::chord)
                .def_rw("offset", &SectionInput::offset)
                .def_rw("dihedral", &SectionInput::dihedral)
                .def_rw("twist", &SectionInput::twist)
                .def_rw("nx", &SectionInput::nx)
                .def_rw("ny", &SectionInput::ny)
                .def_rw("x_distribution", &SectionInput::x_distribution)
                .def_rw("y_distribution", &SectionInput::y_distribution)
                .def_rw("left_foil", &SectionInput::left_foil)
                .def_rw("right_foil", &SectionInput::right_foil);

        nb::class_<PointMassInput>(m, "PointMassInput", "Plain point mass record for build_plane (use flow5.PointMass).")
                .def(nb::init<>())
                .def_rw("mass", &PointMassInput::mass)
                .def_rw("position", &PointMassInput::position)
                .def_rw("tag", &PointMassInput::tag);

        nb::class_<WingInput>(m, "WingInput", "Plain wing record for build_plane (use flow5.WingSpec).")
                .def(nb::init<>())
                .def_rw("name", &WingInput::name)
                .def_rw("type", &WingInput::type)
                .def_rw("position", &WingInput::position)
                .def_rw("rx", &WingInput::rx)
                .def_rw("ry", &WingInput::ry)
                .def_rw("symmetric", &WingInput::symmetric)
                .def_rw("two_sided", &WingInput::two_sided)
                .def_rw("closed_inner_side", &WingInput::closed_inner_side)
                .def_rw("tip_strips", &WingInput::tip_strips)
                .def_rw("structural_mass", &WingInput::structural_mass)
                .def_rw("sections", &WingInput::sections)
                .def_rw("point_masses", &WingInput::point_masses);

        bindFuseInputs(m);

        nb::class_<FlapInfo>(m, "Flap", "Trailing-edge flap of a plane, in the core's order (per wing, left to right tip).")
                .def_ro("wing", &FlapInfo::wing, "Wing index (file or build order).")
                .def_ro("index", &FlapInfo::index, "Flap index on the wing, 0 = leftmost.")
                .def_ro("name", &FlapInfo::name, "Core name '<wing>_flap_<n>', n counted from 1.")
                .def_ro("side", &FlapInfo::side, "'left' or 'right' half of a two-sided wing, 'single' on a single-sided wing (e.g. a fin).")
                .def("__repr__", [](FlapInfo const &f)
                     { return "<flow5.Flap '" + f.name + "' (" + f.side + ")>"; });

        m.def("plane_inputs", &planeInputs, nb::arg("plane"),
              "Wing, point mass and NURBS fuselage records of a plane (fuselage None if it has none), as passed to "
              "build_plane (case export).");

        m.def("build_plane", &buildPlane, nb::arg("name"), nb::arg("wings"), nb::arg("point_masses"),
              nb::arg("thick_surfaces") = false, nb::arg("fuse") = nb::none(),
              "Build a plane from wing records and an optional NURBS fuselage record with the core's builders and mesh "
              "it (triangular). The foils must already exist. Prefer flow5.build_plane, which takes flow5.WingSpec and "
              "flow5.FuseSpec objects.");
    }

} // namespace flow5py
