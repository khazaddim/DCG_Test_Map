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
    OutOfBoundsPolicy,
    Scene3D,
    SolidMaterial,
    TerrainMode,
    TraversalSettings,
)


WORLD_W = 120.0
WORLD_H = 180.0
GRID_STEP = 4.0
FLOOR_GRID_STEP = GRID_STEP
AVATAR_SIZE = 4.0
AVATAR_HEIGHT = 5.5
AVATAR_START_XY = (WORLD_W * 0.5, WORLD_H * 0.5)
COLLISION_GAP = 1.0
PART_GAP = 0.2
WALL_HEIGHT = 64.0
PILLAR_HEIGHT = 55.0

ROOM_ENABLED = True
FLOOR_GRID_ENABLED = True
PILLARS_ENABLED = True
THRONE_ENABLED = True
WINDOWS_ENABLED = True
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
    ("back wall", "BACK_WALL_ENABLED", (60.0, 178.0), (120.0, 4.0)),
    ("left wall", "LEFT_WALL_ENABLED", (2.0, 87.9), (4.0, 175.8)),
    ("right wall", "RIGHT_WALL_ENABLED", (118.0, 87.9), (4.0, 175.8)),
    ("front wall", "FRONT_WALL_ENABLED", (60.0, 2.0), (111.6, 4.0)),
)
PILLAR_CENTERS = tuple((x, y) for x in (24.0, 96.0) for y in (42.0, 74.0, 106.0, 138.0))
PILLAR_BASE_WIDTH = 14.0
PILLAR_SHAFT_WIDTH = 10.0
WINDOW_CENTERS = (32.0, 88.0)
WINDOW_TEXTURE_SIZE = (128, 512)
DAIS_CENTER = (60.0, 158.0)
DAIS_SIZE = (24.0, 14.0)
STEP_CENTER = (60.0, 148.8)
STEP_SIZE = (20.0, 4.0)


def effective_world_flags() -> dict[str, bool]:
    return {
        "ROOM_ENABLED": ROOM_ENABLED,
        "FLOOR_GRID_ENABLED": ROOM_ENABLED and FLOOR_GRID_ENABLED,
        "PILLARS_ENABLED": ROOM_ENABLED and PILLARS_ENABLED,
        "THRONE_ENABLED": ROOM_ENABLED and THRONE_ENABLED,
        "WINDOWS_ENABLED": ROOM_ENABLED and BACK_WALL_ENABLED and WINDOWS_ENABLED,
        **{flag: ROOM_ENABLED and globals()[flag] for _, flag, _, _ in WALL_SPECS},
    }


def enabled_wall_specs() -> tuple[tuple[str, tuple[float, float], tuple[float, float]], ...]:
    flags = effective_world_flags()
    return tuple((name, center, size) for name, flag, center, size in WALL_SPECS if flags[flag])


def create_road_texture(context: dcg.Context) -> dcg.Texture | None:
    """Create the night-window artwork through the host's reloadable resource hook."""
    if not effective_world_flags()["WINDOWS_ENABLED"]:
        return None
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
                if moon and not moon_cutout:
                    color = (232, 224, 191)
                if any((x - sx) ** 2 + (y - sy) ** 2 <= 2 for sx, sy in stars):
                    color = (224, 219, 198)
                if dx < 2 or abs(y - 265) < 2 or abs(y - 400) < 2:
                    color = (177, 139, 94)
                if 240 < y < 290 and abs(dx + abs(y - 265) * 0.9 - 24) < 2:
                    color = (203, 169, 112)
            offset = (y * width + x) * 4
            pixels[offset:offset + 4] = bytes((*color, 255))
    texture = dcg.Texture(context)
    texture.set_value(memoryview(pixels).cast("B", shape=(height, width, 4)))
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
        ((0.0, 0.0, 48.0, WORLD_H), floor),
        ((48.0, 0.0, 72.0, WORLD_H), aisle),
        ((72.0, 0.0, WORLD_W, WORLD_H), floor),
    ):
        scene.add(GroundPlane3D(bounds=bounds, z=0.0, material=material))
    if ROOM_ENABLED:
        for x in (49.0, 51.0, 69.0, 71.0):
            add_floor_line(scene, (x, 4.0), (x, 148.0), INLAY_COLOR)
        # A geometric crown on the central aisle marks the encounter floor.
        crown = ((53.0, 92.0), (54.5, 101.0), (57.5, 96.0), (60.0, 103.0),
                 (62.5, 96.0), (65.5, 101.0), (67.0, 92.0), (53.0, 92.0))
        for start, end in zip(crown, crown[1:]):
            add_floor_line(scene, start, end, INLAY_COLOR)
    if flags["FLOOR_GRID_ENABLED"]:
        xs = sorted({index * FLOOR_GRID_STEP for index in range(int(WORLD_W // FLOOR_GRID_STEP) + 1)} | {WORLD_W})
        ys = sorted({index * FLOOR_GRID_STEP for index in range(int(WORLD_H // FLOOR_GRID_STEP) + 1)} | {WORLD_H})
        for x in xs:
            add_floor_line(scene, (x, 0.0), (x, WORLD_H), FLOOR_GRID_COLOR)
        for y in ys:
            add_floor_line(scene, (0.0, y), (WORLD_W, y), FLOOR_GRID_COLOR)


def build_scene(road_texture: dcg.Texture | None = None) -> tuple[Scene3D, Box3D]:
    scene = Scene3D(background=SKY_COLOR)
    add_floor(scene)
    flags = effective_world_flags()
    for _name, (x, y), (width, depth) in enabled_wall_specs():
        scene.add(Box3D(center=(x, y, PART_GAP), size=(width, depth, WALL_HEIGHT), material=WALL_MATERIAL))
    if flags["WINDOWS_ENABLED"]:
        window_material = (
            ImageMaterial(
                texture=road_texture, tessellation=6,
                uv_coordinates=((0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)),
                fill=WALL_MATERIAL.fill, outline=None, thickness=-1.0, shaded=False,
            )
            if road_texture is not None else WALL_MATERIAL
        )
        for x in WINDOW_CENTERS:
            scene.add(Box3D(
                center=(x, 175.7, 8.0), size=(13.0, 0.2, 48.0), material=WALL_MATERIAL,
                face_materials=(None, None, window_material, None, None, None),
            ))
    if flags["PILLARS_ENABLED"]:
        for x, y in PILLAR_CENTERS:
            scene.add(Box3D(center=(x, y, PART_GAP), size=(PILLAR_BASE_WIDTH, PILLAR_BASE_WIDTH, 2.0), material=TRIM_MATERIAL))
            scene.add(Box3D(center=(x, y, 2.4), size=(PILLAR_SHAFT_WIDTH, PILLAR_SHAFT_WIDTH, PILLAR_HEIGHT), material=PILLAR_MATERIAL))
            scene.add(Box3D(center=(x, y, 57.6), size=(PILLAR_BASE_WIDTH, PILLAR_BASE_WIDTH, 2.0), material=TRIM_MATERIAL))
    if flags["THRONE_ENABLED"]:
        scene.add(Box3D(center=(*STEP_CENTER, PART_GAP), size=(*STEP_SIZE, 1.5), material=DAIS_MATERIAL))
        scene.add(Box3D(center=(*DAIS_CENTER, PART_GAP), size=(*DAIS_SIZE, 3.0), material=DAIS_MATERIAL))
        scene.add(Box3D(center=(60.0, 159.0, 3.4), size=(8.0, 7.0, 3.0), material=THRONE_MATERIAL))
        scene.add(Box3D(center=(60.0, 162.0, 6.6), size=(8.0, 1.0, 12.0), material=THRONE_MATERIAL))
        for x in (55.4, 64.6):
            scene.add(Box3D(center=(x, 159.0, 3.4), size=(0.8, 7.0, 6.0), material=TRIM_MATERIAL))
    avatar = Box3D(
        center=(*AVATAR_START_XY, 0.0), size=(AVATAR_SIZE, AVATAR_SIZE, AVATAR_HEIGHT),
        material=AVATAR_MATERIAL,
    )
    scene.add(avatar)
    return scene, avatar


def build_collision_world() -> CollisionWorld:
    collisions = CollisionWorld(gap=COLLISION_GAP)
    flags = effective_world_flags()
    for name, center, size in enabled_wall_specs():
        collisions.add(name, AabbFootprint.from_center(*center, *size))
    if flags["PILLARS_ENABLED"]:
        for index, center in enumerate(PILLAR_CENTERS, 1):
            collisions.add(f"pillar {index}", AabbFootprint.from_center(*center, PILLAR_BASE_WIDTH, PILLAR_BASE_WIDTH))
    if flags["THRONE_ENABLED"]:
        collisions.add("throne dais", AabbFootprint.from_center(*DAIS_CENTER, *DAIS_SIZE))
        collisions.add("dais step", AabbFootprint.from_center(*STEP_CENTER, *STEP_SIZE))
    return collisions


def build_terrain_surface() -> None:
    return None


def build_traversal_settings() -> TraversalSettings:
    return TraversalSettings(
        mode=TerrainMode.FLAT, fallback_ground_z=0.0,
        out_of_bounds_policy=OutOfBoundsPolicy.USE_FALLBACK_GROUND,
    )
