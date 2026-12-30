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

// Plain input records for build_plane shared by geometry.cpp (wings) and fuse.cpp (NURBS fuselage, issue #22).
// The pythonic description objects live in flow5/geometry.py.

#pragma once

#include <cmath>
#include <optional>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

#include <planexfl.h>
#include <pointmass.h>

#include "session.h"

namespace flow5py
{
    using Point3 = std::tuple<double, double, double>;
    using FramePoint = std::tuple<double, double>; // (y, z) [m]

    struct PointMassInput
    {
            double mass = 0.0; // kg
            Point3 position{0.0, 0.0, 0.0};
            std::string tag;
    };

    /** A fuselage frame: control points of the right half, from the top to the keel. */
    struct FrameInput
    {
            double x = 0.0; // m
            std::vector<FramePoint> points;
            int x_panels = 1;   // quad mesh panels from this frame to the next
            double angle = 0.0; // deg, rotation about the y axis
    };

    struct FuseInput
    {
            std::string name;
            Point3 position{0.0, 0.0, 0.0};
            int x_panels = 0, hoop_panels = 0; // NURBS mesh panels along x and around the hoop
            int u_degree = 0, v_degree = 0;    // NURBS degrees along x (frames) and around the hoop (points)
            double u_edge_weight = 1.0, v_edge_weight = 1.0;
            double bunch_amplitude = 0.0, bunch_distribution = 0.0; // both in [0, 1]
            double structural_mass = 0.0;                           // kg
            std::vector<FrameInput> frames;
            std::vector<PointMassInput> point_masses;
    };

    inline PointMass point_mass(PointMassInput const &input)
    {
        auto const [x, y, z] = input.position;
        bool const finite = std::isfinite(input.mass) && std::isfinite(x) && std::isfinite(y) && std::isfinite(z);
        if(!finite || input.mass < 0.0)
            throw std::invalid_argument("point mass '" + input.tag + "' needs a finite mass >= 0 and position");
        return PointMass(input.mass, {x, y, z}, input.tag);
    }

    inline PointMassInput point_mass_input(PointMass const &pm)
    {
        return {pm.mass(), {pm.position().x, pm.position().y, pm.position().z}, pm.tag()};
    }

    /** Checks the record and adds it to the plane as a NURBS fuselage, as the XML reader does. */
    void add_fuse(PlaneXfl *pPlane, FuseInput const &input);

    /** The plane's fuselage as a record (inverse of add_fuse); throws if it is not a single NURBS fuselage. */
    std::optional<FuseInput> fuse_input(PlaneXfl const *pPlane);

    /** Registers FrameInput and FuseInput; call after PointMassInput is registered. */
    void bind_fuse_inputs(nb::module_ &m);
} // namespace flow5py
