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

// NURBS fuselages for build_plane (issue #22): the records are filled into the core's FuseNurbs in the
// order of XflXmlReader::readFuseXfl, so a fuselage built here equals the one read from a plane XML.

#include <algorithm>
#include <memory>
#include <string>
#include <vector>

#include <nanobind/nanobind.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <frame.h>
#include <fuse.h>
#include <fusenurbs.h>
#include <fusexfl.h>
#include <nurbssurface.h>

#include "geometry_inputs.h"

namespace flow5py
{
    namespace
    {
        constexpr int MAX_FRAMES = 100;
        constexpr int MAX_FRAME_POINTS = 100;
        constexpr int MAX_FUSE_PANELS = 200; // per direction; the dense panel solve limits the total anyway
        constexpr int U_AXIS_X = 0;          // NURBSSurface axis indexes, as written by the XML writer
        constexpr int V_AXIS_Z = 2;

        bool finite(std::initializer_list<double> values)
        {
            return std::all_of(values.begin(), values.end(), [](double v)
                               { return std::isfinite(v); });
        }


        bool in_range(int value, int low, int high) { return value >= low && value <= high; }


        void validate_frame(std::string const &where, FrameInput const &frame, std::size_t nPoints)
        {
            if(!finite({frame.x, frame.angle}) || !in_range(frame.x_panels, 1, MAX_FUSE_PANELS))
                throw std::invalid_argument(where + "needs a finite x and angle and x_panels in [1, " +
                                            std::to_string(MAX_FUSE_PANELS) + "]");
            if(frame.points.size() != nPoints)
                throw std::invalid_argument(where + "has " + std::to_string(frame.points.size()) +
                                            " points; all frames need the same number of points");
            bool const finitePoints = std::all_of(frame.points.begin(), frame.points.end(), [](FramePoint const &p)
                                                  { return finite({std::get<0>(p), std::get<1>(p)}); });
            if(!finitePoints)
                throw std::invalid_argument(where + "needs finite (y, z) points");
        }


        void validate_frames(FuseInput const &fuse)
        {
            std::string const where = "fuselage '" + fuse.name + "': ";
            if(!in_range(int(fuse.frames.size()), 2, MAX_FRAMES))
                throw std::invalid_argument(where + "needs 2 to " + std::to_string(MAX_FRAMES) + " frames");
            std::size_t const nPoints = fuse.frames.front().points.size();
            if(!in_range(int(nPoints), 2, MAX_FRAME_POINTS))
                throw std::invalid_argument(where + "frames need 2 to " + std::to_string(MAX_FRAME_POINTS) + " points");
            for(std::size_t i = 0; i < fuse.frames.size(); ++i)
            {
                validate_frame(where + "frame " + std::to_string(i) + " ", fuse.frames[i], nPoints);
                if(i > 0 && !(fuse.frames[i].x > fuse.frames[i - 1].x))
                    throw std::invalid_argument(where + "frame x positions must increase from nose to tail");
            }
        }


        void validate_fuse(FuseInput const &fuse)
        {
            auto const [x, y, z] = fuse.position;
            std::string const where = "fuselage '" + fuse.name + "': ";
            if(fuse.name.empty())
                throw std::invalid_argument("fuselage name must not be empty");
            if(!finite({x, y, z, fuse.u_edge_weight, fuse.v_edge_weight, fuse.structural_mass}) ||
               !(fuse.u_edge_weight > 0.0) || !(fuse.v_edge_weight > 0.0) || fuse.structural_mass < 0.0)
                throw std::invalid_argument(where + "position must be finite, edge weights > 0 and mass >= 0");
            if(!(fuse.bunch_amplitude >= 0.0 && fuse.bunch_amplitude <= 1.0) ||
               !(fuse.bunch_distribution >= 0.0 && fuse.bunch_distribution <= 1.0))
                throw std::invalid_argument(where + "bunch_amplitude and bunch_distribution must be in [0, 1]");
            if(!in_range(fuse.x_panels, 1, MAX_FUSE_PANELS) || !in_range(fuse.hoop_panels, 1, MAX_FUSE_PANELS))
                throw std::invalid_argument(where + "x_panels and hoop_panels must be in [1, " +
                                            std::to_string(MAX_FUSE_PANELS) + "]");
            validate_frames(fuse);
            // NURBSSurface::setKnots assumes degree < number of control points in each direction
            int const nFrames = int(fuse.frames.size());
            int const nPoints = int(fuse.frames.front().points.size());
            if(!in_range(fuse.u_degree, 1, nFrames - 1) || !in_range(fuse.v_degree, 1, nPoints - 1))
                throw std::invalid_argument(where + "requires 1 <= u_degree < number of frames (" +
                                            std::to_string(nFrames) + ") and 1 <= v_degree < points per frame (" +
                                            std::to_string(nPoints) + ")");
        }


        void fill_nurbs(NURBSSurface &nurbs, FuseInput const &input)
        {
            nurbs.clearFrames();
            nurbs.setuDegree(input.u_degree);
            nurbs.setvDegree(input.v_degree);
            nurbs.setUAxis(U_AXIS_X);
            nurbs.setVAxis(V_AXIS_Z);
            nurbs.setuEdgeWeight(input.u_edge_weight);
            nurbs.setvEdgeWeight(input.v_edge_weight);
            nurbs.setBunchAmplitude(input.bunch_amplitude);
            nurbs.setBunchDistribution(input.bunch_distribution);
            for(FrameInput const &f : input.frames)
            {
                Frame &frame = nurbs.appendNewFrame();
                frame.clearCtrlPoints();
                frame.setAngle(f.angle);
                frame.setPosition({f.x, 0.0, 0.0}); // before the points: setPosition shifts existing points in z
                for(auto const &[y, z] : f.points)
                    frame.appendPoint({f.x, y, z});
            }
        }
    } // namespace

    void add_fuse(PlaneXfl *pPlane, FuseInput const &input)
    {
        validate_fuse(input);
        std::vector<PointMass> pointMasses;
        for(PointMassInput const &pm : input.point_masses)
            pointMasses.push_back(point_mass(pm));

        auto pFuse = std::make_unique<FuseNurbs>();
        pFuse->setName(input.name);
        pFuse->clearXPanels();
        pFuse->clearHPanels();
        pFuse->setStructuralMass(input.structural_mass);
        pFuse->setPointMasses(pointMasses);
        auto const [x, y, z] = input.position;
        pFuse->setPosition({x, y, z});
        pFuse->setNxNurbsPanels(input.x_panels);
        pFuse->setNhNurbsPanels(input.hoop_panels);
        fill_nurbs(pFuse->nurbs(), input);
        std::vector<int> xPanels;
        for(FrameInput const &f : input.frames)
            xPanels.push_back(f.x_panels);
        pFuse->setXPanels(xPanels);
        pFuse->resizeHPanels(pFuse->sideLineCount());
        pFuse->setPanelPos();

        pFuse->makeFuseGeometry();
        std::string log;
        pFuse->makeDefaultTriMesh(log, "");
        pPlane->addFuse(pFuse.release());
    }


    std::optional<FuseInput> fuse_input(PlaneXfl const *pPlane)
    {
        if(!pPlane->hasFuse())
            return std::nullopt;
        if(pPlane->nFuse() > 1)
            throw std::invalid_argument("plane '" + pPlane->name() + "' has " + std::to_string(pPlane->nFuse()) +
                                        " fuselages; build_plane records describe one");
        FuseXfl const *pFuse = dynamic_cast<FuseXfl const *>(pPlane->fuseAt(0));
        if(!pFuse || !pFuse->isSplineType())
            throw std::invalid_argument("plane '" + pPlane->name() +
                                        "' has a fuselage that is not of the NURBS type, which build_plane records "
                                        "cannot describe");
        NURBSSurface const &nurbs = pFuse->nurbs();
        FuseInput fuse;
        fuse.name = pFuse->name();
        fuse.position = {pFuse->position().x, pFuse->position().y, pFuse->position().z};
        fuse.x_panels = pFuse->nxNurbsPanels();
        fuse.hoop_panels = pFuse->nhNurbsPanels();
        fuse.u_degree = nurbs.uDegree();
        fuse.v_degree = nurbs.vDegree();
        fuse.u_edge_weight = nurbs.uEdgeWeight();
        fuse.v_edge_weight = nurbs.vEdgeWeight();
        fuse.bunch_amplitude = nurbs.bunchAmplitude();
        fuse.bunch_distribution = nurbs.bunchDist();
        fuse.structural_mass = pFuse->structuralMass();
        for(int i = 0; i < pFuse->frameCount(); ++i)
        {
            Frame const &frame = pFuse->frameAt(i);
            FrameInput f{frame.position().x, {}, pFuse->xPanels(i), frame.angle()};
            for(int ip = 0; ip < frame.nCtrlPoints(); ++ip)
                f.points.emplace_back(frame.pointAt(ip).y, frame.pointAt(ip).z);
            fuse.frames.push_back(f);
        }
        for(PointMass const &pm : pFuse->inertia().pointMasses())
            fuse.point_masses.push_back(point_mass_input(pm));
        return fuse;
    }


    void bind_fuse_inputs(nb::module_ &m)
    {
        nb::class_<FrameInput>(m, "FrameInput", "Plain fuselage frame record for build_plane (use flow5.Frame).")
                .def(nb::init<>())
                .def_rw("x", &FrameInput::x)
                .def_rw("points", &FrameInput::points)
                .def_rw("x_panels", &FrameInput::x_panels)
                .def_rw("angle", &FrameInput::angle);

        nb::class_<FuseInput>(m, "FuseInput", "Plain NURBS fuselage record for build_plane (use flow5.FuseSpec).")
                .def(nb::init<>())
                .def_rw("name", &FuseInput::name)
                .def_rw("position", &FuseInput::position)
                .def_rw("x_panels", &FuseInput::x_panels)
                .def_rw("hoop_panels", &FuseInput::hoop_panels)
                .def_rw("u_degree", &FuseInput::u_degree)
                .def_rw("v_degree", &FuseInput::v_degree)
                .def_rw("u_edge_weight", &FuseInput::u_edge_weight)
                .def_rw("v_edge_weight", &FuseInput::v_edge_weight)
                .def_rw("bunch_amplitude", &FuseInput::bunch_amplitude)
                .def_rw("bunch_distribution", &FuseInput::bunch_distribution)
                .def_rw("structural_mass", &FuseInput::structural_mass)
                .def_rw("frames", &FuseInput::frames)
                .def_rw("point_masses", &FuseInput::point_masses);
    }
} // namespace flow5py
