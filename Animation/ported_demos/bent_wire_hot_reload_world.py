"""Editable rectangular wire with one centered, constant-section XY bend.

Dimensions are illustrative model units, not measurements from the reference
image. The incoming leg follows +X; the bend turns toward +Y. Z is thickness.
The centerline's halfway point stays at the origin. Use the live sliders,
or edit these defaults, save, then Reload wire.

Angle is deflection from straight (0 to 90 degrees), not the included angle.
Radius is measured to the centerline. Developed length stays fixed:
each straight leg has length (WIRE_LENGTH - BEND_RADIUS * angle_radians) / 2.
Mesh step is the maximum angular span per bend segment. Larger steps use fewer
triangles; an even number of segments (at least two) preserves the midpoint.
This is a geometric constant-section sweep, not a forming/strain simulation.
"""

from __future__ import annotations

import math
from dataclasses import replace

from Animation.draw_in_window_3d_framework import Box3D, Scene3D, SolidMaterial, TriangleMesh3D
from Animation.draw_in_window_3d_framework.math3d import Vec3


WIRE_LENGTH = 100.0
WIRE_WIDTH = 4.0
WIRE_THICKNESS = 2.0
BEND_ANGLE_DEG = 0.0
BEND_RADIUS = 10.0
BEND_STEP_DEG = 3.0
WIRE_MATERIAL = SolidMaterial(
    fill=(184, 115, 51), outline=(64, 40, 24), thickness=-1.0, shaded=True,
)


def build_scene(
    *,
    length: float | None = None,
    width: float | None = None,
    thickness: float | None = None,
    bend_angle_deg: float | None = None,
    bend_radius: float | None = None,
    bend_step_deg: float | None = None,
) -> tuple[Scene3D, Box3D | TriangleMesh3D]:
    """Build fresh geometry, rejecting impossible combinations before publication."""
    length = WIRE_LENGTH if length is None else length
    width = WIRE_WIDTH if width is None else width
    thickness = WIRE_THICKNESS if thickness is None else thickness
    bend_angle_deg = BEND_ANGLE_DEG if bend_angle_deg is None else bend_angle_deg
    bend_radius = BEND_RADIUS if bend_radius is None else bend_radius
    bend_step_deg = BEND_STEP_DEG if bend_step_deg is None else bend_step_deg
    for name, value in (
        ("WIRE_LENGTH", length),
        ("WIRE_WIDTH", width),
        ("WIRE_THICKNESS", thickness),
        ("BEND_RADIUS", bend_radius),
        ("BEND_STEP_DEG", bend_step_deg),
    ):
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError(f"{name} must be finite and greater than zero")
    if not math.isfinite(bend_angle_deg) or not 0.0 <= bend_angle_deg <= 90.0:
        raise ValueError("BEND_ANGLE_DEG must be between 0 and 90 degrees")

    scene = Scene3D()
    wire: Box3D | TriangleMesh3D
    if bend_angle_deg == 0.0:
        wire = Box3D(
            center=(0.0, 0.0, -thickness * 0.5),
            size=(length, width, thickness),
            material=WIRE_MATERIAL,
        )
    else:
        angle = math.radians(bend_angle_deg)
        if bend_radius <= width * 0.5:
            raise ValueError("Centerline bend radius must exceed half the wire width")
        if bend_radius * angle > length:
            raise ValueError("Bend arc exceeds wire length; reduce angle or radius, or increase length")
        wire = _build_bent_wire(length, width, thickness, angle, bend_radius, bend_step_deg)
    scene.add(wire)
    return scene, wire


def _build_bent_wire(
    length: float, width: float, thickness: float, angle: float, radius: float, step_deg: float,
) -> TriangleMesh3D:
    leg_length = (length - radius * angle) * 0.5
    steps = 2 * max(1, math.ceil(math.degrees(angle) / (2 * step_deg)))
    offset_x = radius * math.sin(angle * 0.5)
    offset_y = radius * math.cos(angle * 0.5)
    stations = [
        (radius * math.sin(phi) - offset_x, offset_y - radius * math.cos(phi), phi)
        for phi in (angle * index / steps for index in range(steps + 1))
    ]
    if leg_length > 0.0:
        x, y, _ = stations[0]
        stations.insert(0, (x - leg_length, y, 0.0))
        x, y, _ = stations[-1]
        stations.append((
            x + leg_length * math.cos(angle), y + leg_length * math.sin(angle), angle,
        ))

    vertices: list[Vec3] = []
    for x, y, phi in stations:
        for across, z in (
            (-width * 0.5, -thickness * 0.5),
            (width * 0.5, -thickness * 0.5),
            (width * 0.5, thickness * 0.5),
            (-width * 0.5, thickness * 0.5),
        ):
            vertices.append((x - across * math.sin(phi), y + across * math.cos(phi), z))

    triangles = [(0, 2, 1), (0, 3, 2)]
    for base in range(0, len(vertices) - 4, 4):
        for side in range(4):
            first = base + side
            second = base + (side + 1) % 4
            triangles.extend(((first, second, second + 4), (first, second + 4, first + 4)))
    end = len(vertices) - 4
    triangles.extend(((end, end + 1, end + 2), (end, end + 2, end + 3)))
    # One closed skin avoids internal end caps; no triangle outlines on flat faces.
    return TriangleMesh3D(
        vertices=tuple(vertices), triangles=tuple(triangles),
        material=replace(WIRE_MATERIAL, outline=None),
    )
