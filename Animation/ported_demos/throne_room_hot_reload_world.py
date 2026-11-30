"""Reloadable, open-ceiling throne room for encounter and renderer profiling."""

from __future__ import annotations

from dataclasses import replace

import dearcygui as dcg

from Animation.draw_in_window_3d_framework import (
    AabbFootprint,
    Box3D,
    CollisionWorld,
    GroundPlane3D,
    ImageMaterial,
    Line3D,
    LineRenderLayer,
    MeshEdgeStyle,
    MeshTerrainSurface,
    OutOfBoundsPolicy,
    Scene3D,
    SolidMaterial,
    TerrainMode,
    TraversalRole,
    TraversalSettings,
    TriangleMesh3D,
    Vec3,
)


WORLD_W = 180.0
WORLD_H = 270.0
GRID_STEP = 4.0
FLOOR_GRID_STEP = GRID_STEP
AVATAR_SIZE = 4.0
AVATAR_HEIGHT = 5.5
AVATAR_START_XY = (WORLD_W * 0.5, WORLD_H * 0.5)
COLLISION_GAP = 1.0
PART_GAP = 0.3
WALL_HEIGHT = 96.0
PILLAR_HEIGHT = 82.5

ROOM_ENABLED = True
FLOOR_GRID_ENABLED = True
PILLARS_ENABLED = True
THRONE_ENABLED = True
WINDOWS_ENABLED = True
ELEVATED_AREAS_ENABLED = True
DIVIDER_ENABLED = True
BACK_WALL_ENABLED = True
LEFT_WALL_ENABLED = True
RIGHT_WALL_ENABLED = False
FRONT_WALL_ENABLED = False

SKY_COLOR = (19, 14, 29)
FLOOR_MATERIAL = SolidMaterial(fill=(76, 69, 84), outline=None, thickness=-1.0, shaded=False)
AISLE_MATERIAL = SolidMaterial(fill=(35, 29, 48), outline=None, thickness=-1.0, shaded=False)
WALL_MATERIAL = SolidMaterial(fill=(83, 72, 92), outline=(43, 35, 52), thickness=-1.0, shaded=True)
PILLAR_MATERIAL = SolidMaterial(fill=(104, 92, 111), outline=(45, 37, 53), thickness=-1.0, shaded=True)
TRIM_MATERIAL = SolidMaterial(fill=(151, 119, 89), outline=(69, 50, 56), thickness=-1.0, shaded=True)
DAIS_MATERIAL = SolidMaterial(fill=(84, 69, 90), outline=(43, 34, 51), thickness=-1.0, shaded=True)
THRONE_MATERIAL = SolidMaterial(fill=(46, 34, 55), outline=(22, 19, 30), thickness=-1.0, shaded=True)
AVATAR_MATERIAL = SolidMaterial(fill=(240, 193, 72), outline=(45, 34, 25), thickness=-2.0, shaded=True)
FLOOR_GRID_COLOR = (110, 97, 113)
INLAY_COLOR = (194, 164, 119)

WALL_SPECS = (
    ("back wall", "BACK_WALL_ENABLED", (90.0, 267.0), (180.0, 6.0)),
    ("left wall", "LEFT_WALL_ENABLED", (3.0, 131.85), (6.0, 263.7)),
    ("right wall", "RIGHT_WALL_ENABLED", (177.0, 131.85), (6.0, 263.7)),
    ("front wall", "FRONT_WALL_ENABLED", (90.0, 3.0), (167.4, 6.0)),
)
PILLAR_CENTERS = tuple((x, y) for x in (40.0, 140.0) for y in (63.0, 111.0, 159.0, 207.0))
PILLAR_BASE_WIDTH = 21.0
PILLAR_SHAFT_WIDTH = 15.0
WINDOW_CENTERS = (48.0, 132.0)
SIDE_WINDOW_CENTERS = (39.0, 87.0, 135.0, 183.0, 231.0)
WINDOW_TEXTURE_SIZE = (128, 512)
DAIS_CENTER = (90.0, 237.0)
DAIS_SIZE = (36.0, 21.0)
STEP_CENTER = (90.0, 223.2)
STEP_SIZE = (30.0, 6.0)
GALLERY_HEIGHT = 12.0
STAIR_STEPS = 6
# Name, x range, stair start/end, and gallery end.
WALKWAYS = (
    ("left gallery", 9.0, 27.0, 24.0, 60.0, 150.0),
    ("right gallery", 153.0, 171.0, 24.0, 60.0, 150.0),
    ("left throne stairs", 54.0, 72.0, 192.0, 222.0, 222.0),
    ("right throne stairs", 108.0, 126.0, 192.0, 222.0, 222.0),
)
THRONE_TERRACE_BOUNDS = (54.0, 222.0, 126.0, 258.0)
DIVIDER_SPECS = (
    ("left divider", (40.5, 174.0, PART_GAP), (63.0, 3.0, 15.0)),
    ("right divider", (139.5, 174.0, PART_GAP), (63.0, 3.0, 15.0)),
)


def effective_world_flags() -> dict[str, bool]:
    return {
        "ROOM_ENABLED": ROOM_ENABLED,
        "FLOOR_GRID_ENABLED": ROOM_ENABLED and FLOOR_GRID_ENABLED,
        "PILLARS_ENABLED": ROOM_ENABLED and PILLARS_ENABLED,
        "THRONE_ENABLED": ROOM_ENABLED and THRONE_ENABLED,
        "ELEVATED_AREAS_ENABLED": ROOM_ENABLED and ELEVATED_AREAS_ENABLED,
        "DIVIDER_ENABLED": ROOM_ENABLED and DIVIDER_ENABLED,
        "WINDOWS_ENABLED": ROOM_ENABLED and WINDOWS_ENABLED and (BACK_WALL_ENABLED or LEFT_WALL_ENABLED),
        **{flag: ROOM_ENABLED and globals()[flag] for _, flag, _, _ in WALL_SPECS},
    }


def enabled_wall_specs() -> tuple[tuple[str, tuple[float, float], tuple[float, float]], ...]:
    flags = effective_world_flags()
    return tuple((name, center, size) for name, flag, center, size in WALL_SPECS if flags[flag])


def window_texture_pixels(include_moon: bool) -> bytearray:
    width, height = WINDOW_TEXTURE_SIZE
    pixels = bytearray(width * height * 4)
    stars = ((37, 130), (80, 107), (48, 180), (100, 190), (27, 235),
             (86, 255), (44, 297), (102, 330), (30, 365), (79, 380))
    for y in range(height):
        for x in range(width):
            dx = abs(x - 63.5)
            outer_top = 18 + dx * 1.65
            inner_top = 32 + dx * 1.65
            outer = dx <= 55 and outer_top <= y <= 488
            inner = dx <= 46 and inner_top <= y <= 478
            if not outer:
                color = (47, 42, 54)
            elif not inner:
                color = (184, 149, 101) if dx > 51 or y > 484 or y - outer_top < 5 else (91, 67, 74)
            else:
                color = (17 + y // 64, 24 + y // 45, 54 + y // 28)
                if y > 405 and y > 437 - abs(x - 38) // 2 and y > 435 - abs(x - 95) // 2:
                    color = (24, 29, 46)
                moon = (x - 81) ** 2 + (y - 157) ** 2 < 16 ** 2
                moon_cutout = (x - 88) ** 2 + (y - 151) ** 2 < 15 ** 2
                if include_moon and moon and not moon_cutout:
                    color = (232, 224, 191)
                if any((x - sx) ** 2 + (y - sy) ** 2 <= 2 for sx, sy in stars):
                    color = (224, 219, 198)
                if dx < 2 or abs(y - 265) < 2 or abs(y - 400) < 2:
                    color = (177, 139, 94)
                if 240 < y < 290 and abs(dx + abs(y - 265) * 0.9 - 24) < 2:
                    color = (203, 169, 112)
            offset = (y * width + x) * 4
            pixels[offset:offset + 4] = bytes((*color, 255))
    return pixels


def create_road_texture(context: dcg.Context) -> dcg.Texture | None:
    """Create a moon/moonless window atlas through the host's resource hook."""
    if not effective_world_flags()["WINDOWS_ENABLED"]:
        return None
    width, height = WINDOW_TEXTURE_SIZE
    moon_pixels = window_texture_pixels(include_moon=True)
    night_pixels = window_texture_pixels(include_moon=False)
    pixels = bytearray(width * 2 * height * 4)
    row_bytes = width * 4
    for y in range(height):
        source = y * row_bytes
        target = source * 2
        pixels[target:target + row_bytes] = moon_pixels[source:source + row_bytes]
        pixels[target + row_bytes:target + row_bytes * 2] = night_pixels[source:source + row_bytes]
    texture = dcg.Texture(context)
    texture.set_value(memoryview(pixels).cast("B", shape=(height, width * 2, 4)))
    return texture


def add_floor_line(scene: Scene3D, start: tuple[float, float], end: tuple[float, float], color: tuple[int, int, int]) -> None:
    scene.add(Line3D(
        start=(*start, 0.0), end=(*end, 0.0), color=color,
        thickness=-1.0, render_layer=LineRenderLayer.UTILITY,
    ))


def add_floor(scene: Scene3D) -> None:
    flags = effective_world_flags()
    floor = replace(FLOOR_MATERIAL, line_occluder=False)
    aisle = replace(AISLE_MATERIAL, line_occluder=False)
    for bounds, material in (
        ((0.0, 0.0, 72.0, WORLD_H), floor),
        ((72.0, 0.0, 108.0, WORLD_H), aisle),
        ((108.0, 0.0, WORLD_W, WORLD_H), floor),
    ):
        scene.add(GroundPlane3D(bounds=bounds, z=0.0, material=material))
    if ROOM_ENABLED:
        for x in (73.5, 76.5, 103.5, 106.5):
            add_floor_line(scene, (x, 6.0), (x, 222.0), INLAY_COLOR)
        # A geometric crown on the central aisle marks the encounter floor.
        crown = ((79.5, 138.0), (81.75, 151.5), (86.25, 144.0), (90.0, 154.5),
                 (93.75, 144.0), (98.25, 151.5), (100.5, 138.0), (79.5, 138.0))
        for start, end in zip(crown, crown[1:]):
            add_floor_line(scene, start, end, INLAY_COLOR)
    if flags["FLOOR_GRID_ENABLED"]:
        xs = sorted({index * FLOOR_GRID_STEP for index in range(int(WORLD_W // FLOOR_GRID_STEP) + 1)} | {WORLD_W})
        ys = sorted({index * FLOOR_GRID_STEP for index in range(int(WORLD_H // FLOOR_GRID_STEP) + 1)} | {WORLD_H})
        for x in xs:
            add_floor_line(scene, (x, 0.0), (x, WORLD_H), FLOOR_GRID_COLOR)
        for y in ys:
            add_floor_line(scene, (0.0, y), (WORLD_W, y), FLOOR_GRID_COLOR)


def build_elevated_meshes() -> tuple[TriangleMesh3D, ...]:
    if not effective_world_flags()["ELEVATED_AREAS_ENABLED"]:
        return ()
    meshes = []
    for _name, x0, x1, y0, stair_end, gallery_end in WALKWAYS:
        quads: list[tuple[Vec3, Vec3, Vec3, Vec3]] = []
        run = (stair_end - y0) / STAIR_STEPS
        for index in range(STAIR_STEPS):
            start, end = y0 + index * run, y0 + (index + 1) * run
            previous_z = GALLERY_HEIGHT * index / STAIR_STEPS
            z = GALLERY_HEIGHT * (index + 1) / STAIR_STEPS
            quads.extend((
                ((x0, start, z), (x1, start, z), (x1, end, z), (x0, end, z)),
                ((x0, start, previous_z), (x1, start, previous_z), (x1, start, z), (x0, start, z)),
                ((x0, start, 0.0), (x0, end, 0.0), (x0, end, z), (x0, start, z)),
                ((x1, end, 0.0), (x1, start, 0.0), (x1, start, z), (x1, end, z)),
            ))
        if gallery_end > stair_end:
            z = GALLERY_HEIGHT
            quads.extend((
                ((x0, stair_end, z), (x1, stair_end, z), (x1, gallery_end, z), (x0, gallery_end, z)),
                ((x0, stair_end, 0.0), (x0, gallery_end, 0.0), (x0, gallery_end, z), (x0, stair_end, z)),
                ((x1, gallery_end, 0.0), (x1, stair_end, 0.0), (x1, stair_end, z), (x1, gallery_end, z)),
                ((x0, gallery_end, 0.0), (x1, gallery_end, 0.0), (x1, gallery_end, z), (x0, gallery_end, z)),
            ))
        meshes.append(_elevated_mesh(quads))
    x0, y0, x1, y1 = THRONE_TERRACE_BOUNDS
    z = GALLERY_HEIGHT
    meshes.append(_elevated_mesh([
        ((x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)),
        ((x0, y0, 0.0), (x0, y1, 0.0), (x0, y1, z), (x0, y0, z)),
        ((x1, y1, 0.0), (x1, y0, 0.0), (x1, y0, z), (x1, y1, z)),
        ((x0, y1, 0.0), (x1, y1, 0.0), (x1, y1, z), (x0, y1, z)),
        ((72.0, y0, 0.0), (108.0, y0, 0.0), (108.0, y0, z), (72.0, y0, z)),
    ]))
    return tuple(meshes)


def _elevated_mesh(quads: list[tuple[Vec3, Vec3, Vec3, Vec3]]) -> TriangleMesh3D:
    vertices = tuple(point for quad in quads for point in quad)
    indices = tuple((index, index + 1, index + 2, index + 3) for index in range(0, len(vertices), 4))
    return TriangleMesh3D.from_quads(
        vertices, indices, DAIS_MATERIAL, cull_back_faces=False,
        quad_edge_classes=tuple(("rim",) * 4 for _quad in quads),
        edge_styles={"rim": MeshEdgeStyle(color=INLAY_COLOR, thickness=-1.0)},
    )


def elevated_barrier_specs() -> tuple[tuple[str, Vec3, Vec3], ...]:
    if not effective_world_flags()["ELEVATED_AREAS_ENABLED"]:
        return ()
    specs = []
    for name, x0, x1, y0, stair_end, gallery_end in WALKWAYS:
        run = (stair_end - y0) / STAIR_STEPS
        intervals = [
            (y0 + index * run, y0 + (index + 1) * run, GALLERY_HEIGHT * (index + 1) / STAIR_STEPS)
            for index in range(STAIR_STEPS)
        ]
        if gallery_end > stair_end:
            intervals.append((stair_end, gallery_end, GALLERY_HEIGHT))
        for index, (start, end, z) in enumerate(intervals):
            for side, x in (("left", x0 - 0.75), ("right", x1 + 0.75)):
                specs.append((
                    f"{name} {side} rail {index}", (x, (start + end) * 0.5, z + PART_GAP),
                    (0.6, end - start - 2 * PART_GAP, 3.0),
                ))
        if gallery_end > stair_end:
            specs.append((f"{name} end rail", ((x0 + x1) * 0.5, gallery_end + 0.75, GALLERY_HEIGHT + PART_GAP),
                          (x1 - x0, 0.6, 3.0)))
    specs.extend((
        ("terrace left rail", (53.25, 240.0, GALLERY_HEIGHT + PART_GAP), (0.6, 35.4, 3.0)),
        ("terrace right rail", (126.75, 240.0, GALLERY_HEIGHT + PART_GAP), (0.6, 35.4, 3.0)),
        ("terrace back rail", (90.0, 258.75, GALLERY_HEIGHT + PART_GAP), (72.0, 0.6, 3.0)),
        ("terrace front rail", (90.0, 221.25, GALLERY_HEIGHT + PART_GAP), (33.0, 0.6, 3.0)),
    ))
    return tuple(specs)


def build_scene(road_texture: dcg.Texture | None = None) -> tuple[Scene3D, Box3D]:
    scene = Scene3D(background=SKY_COLOR)
    add_floor(scene)
    flags = effective_world_flags()
    for mesh in build_elevated_meshes():
        scene.add(mesh)
    for _name, center, size in elevated_barrier_specs():
        scene.add(Box3D(center=center, size=size, material=TRIM_MATERIAL))
    if flags["DIVIDER_ENABLED"]:
        for _name, center, size in DIVIDER_SPECS:
            scene.add(Box3D(center=center, size=size, material=WALL_MATERIAL))
    for _name, (x, y), (width, depth) in enabled_wall_specs():
        scene.add(Box3D(center=(x, y, PART_GAP), size=(width, depth, WALL_HEIGHT), material=WALL_MATERIAL))
    if flags["WINDOWS_ENABLED"]:
        moon_material = (
            ImageMaterial(
                texture=road_texture, tessellation=6,
                uv_coordinates=((0.0, 1.0), (0.5, 1.0), (0.5, 0.0), (0.0, 0.0)),
                fill=WALL_MATERIAL.fill, outline=None, thickness=-1.0, shaded=False,
            )
            if road_texture is not None else WALL_MATERIAL
        )
        night_material = (
            replace(moon_material, uv_coordinates=((0.5, 1.0), (1.0, 1.0), (1.0, 0.0), (0.5, 0.0)))
            if isinstance(moon_material, ImageMaterial) else WALL_MATERIAL
        )
        if flags["BACK_WALL_ENABLED"]:
            for index, x in enumerate(WINDOW_CENTERS):
                scene.add(Box3D(
                    center=(x, 263.55, 12.0), size=(19.5, 0.3, 72.0), material=WALL_MATERIAL,
                    face_materials=(None, None, moon_material if index == 0 else night_material, None, None, None),
                ))
        if flags["LEFT_WALL_ENABLED"]:
            for y in SIDE_WINDOW_CENTERS:
                scene.add(Box3D(
                    center=(6.45, y, 12.0), size=(0.3, 19.5, 72.0), material=WALL_MATERIAL,
                    face_materials=(None, None, None, night_material, None, None),
                ))
    if flags["PILLARS_ENABLED"]:
        for x, y in PILLAR_CENTERS:
            scene.add(Box3D(center=(x, y, PART_GAP), size=(PILLAR_BASE_WIDTH, PILLAR_BASE_WIDTH, 3.0), material=TRIM_MATERIAL))
            scene.add(Box3D(center=(x, y, 3.6), size=(PILLAR_SHAFT_WIDTH, PILLAR_SHAFT_WIDTH, PILLAR_HEIGHT), material=PILLAR_MATERIAL))
            scene.add(Box3D(center=(x, y, 86.4), size=(PILLAR_BASE_WIDTH, PILLAR_BASE_WIDTH, 3.0), material=TRIM_MATERIAL))
    if flags["THRONE_ENABLED"]:
        base = GALLERY_HEIGHT if flags["ELEVATED_AREAS_ENABLED"] else 0.0
        if not flags["ELEVATED_AREAS_ENABLED"]:
            scene.add(Box3D(center=(*STEP_CENTER, PART_GAP), size=(*STEP_SIZE, 2.25), material=DAIS_MATERIAL))
        scene.add(Box3D(center=(*DAIS_CENTER, base + PART_GAP), size=(*DAIS_SIZE, 4.5), material=DAIS_MATERIAL))
        scene.add(Box3D(center=(90.0, 238.5, base + 5.1), size=(12.0, 10.5, 4.5), material=THRONE_MATERIAL))
        scene.add(Box3D(center=(90.0, 243.0, base + 9.9), size=(12.0, 1.5, 18.0), material=THRONE_MATERIAL))
        for x in (83.1, 96.9):
            scene.add(Box3D(center=(x, 238.5, base + 5.1), size=(1.2, 10.5, 9.0), material=TRIM_MATERIAL))
    avatar = Box3D(
        center=(*AVATAR_START_XY, 0.0), size=(AVATAR_SIZE, AVATAR_SIZE, AVATAR_HEIGHT),
        material=AVATAR_MATERIAL,
    )
    scene.add(avatar)
    return scene, avatar


def build_collision_world() -> CollisionWorld:
    collisions = CollisionWorld(gap=COLLISION_GAP)
    flags = effective_world_flags()
    if flags["ELEVATED_AREAS_ENABLED"]:
        collisions.add(
            "room terrain", AabbFootprint(0.0, 0.0, WORLD_W, WORLD_H),
            role=TraversalRole.TRAVERSABLE, terrain=build_terrain_surface(),
        )
    for name, (x, y, _z), (width, depth, _height) in elevated_barrier_specs():
        collisions.add(name, AabbFootprint.from_center(x, y, width, depth))
    if flags["DIVIDER_ENABLED"]:
        for name, (x, y, _z), (width, depth, _height) in DIVIDER_SPECS:
            collisions.add(name, AabbFootprint.from_center(x, y, width, depth))
    for name, center, size in enabled_wall_specs():
        collisions.add(name, AabbFootprint.from_center(*center, *size))
    if flags["PILLARS_ENABLED"]:
        for index, center in enumerate(PILLAR_CENTERS, 1):
            collisions.add(f"pillar {index}", AabbFootprint.from_center(*center, PILLAR_BASE_WIDTH, PILLAR_BASE_WIDTH))
    if flags["THRONE_ENABLED"]:
        collisions.add("throne dais", AabbFootprint.from_center(*DAIS_CENTER, *DAIS_SIZE))
        if not flags["ELEVATED_AREAS_ENABLED"]:
            collisions.add("dais step", AabbFootprint.from_center(*STEP_CENTER, *STEP_SIZE))
    return collisions


def build_terrain_surface() -> MeshTerrainSurface | None:
    if not effective_world_flags()["ELEVATED_AREAS_ENABLED"]:
        return None
    vertices: list[Vec3] = [(0.0, 0.0, 0.0), (WORLD_W, 0.0, 0.0), (WORLD_W, WORLD_H, 0.0), (0.0, WORLD_H, 0.0)]
    triangles = [(0, 1, 2), (0, 2, 3)]
    for mesh in build_elevated_meshes():
        offset = len(vertices)
        vertices.extend(mesh.vertices)
        triangles.extend(tuple(index + offset for index in triangle) for triangle in mesh.triangles)
    return MeshTerrainSurface(tuple(vertices), tuple(triangles))


def build_traversal_settings() -> TraversalSettings:
    return TraversalSettings(
        mode=TerrainMode.FOLLOW_SURFACE if effective_world_flags()["ELEVATED_AREAS_ENABLED"] else TerrainMode.FLAT,
        fallback_ground_z=0.0,
        out_of_bounds_policy=OutOfBoundsPolicy.USE_FALLBACK_GROUND,
    )
