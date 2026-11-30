"""A faceted lakeside hillside with switchbacks, terraced homes, and sprites.

Road, water, and meadow cells partition one mesh, without stacked ground
decals. Small level terraces keep buildings and yaw-facing foliage clear of
the surrounding slopes. All resources belong to this reloadable module.
"""

from __future__ import annotations

import math

import dearcygui as dcg

from Animation.draw_in_window_3d_framework import (
    AabbFootprint, AnimatedImageMaterial, AnimationProjection, Billboard3D,
    Box3D, CollisionWorld, MeshEdgeStyle, MeshTerrainSurface,
    OutOfBoundsPolicy, Scene3D, SolidMaterial, TerrainMode, TriangleMesh3D,
    TraversalRole, TraversalSettings, Vec3,
)


WORLD_W = WORLD_H = 240.0
GRID_STEP = 4.0
AVATAR_SIZE = 4.0
AVATAR_HEIGHT = 6.0
AVATAR_START_XY = (130.0, 150.0)
COLLISION_GAP = 0.5
CELL_SIZE = 20.0
ROAD_PATH = ((70.0, 90.0), (190.0, 90.0), (190.0, 150.0),
             (70.0, 150.0), (70.0, 210.0), (190.0, 210.0))
ROAD_CELLS = frozenset(
    [(column, row) for row in (4, 7, 10) for column in range(3, 10)]
    + [(9, row) for row in (5, 6)]
    + [(3, row) for row in (8, 9)]
)
LAKE_SIZE = 80.0
HILL_GRADE = 0.28
MAX_SLOPE_DEGREES = 38.0
SKY_COLOR = (135, 206, 235)

HOUSES_ENABLED = True
FOLIAGE_ENABLED = True
WATER_ENABLED = True
ROAD_ENABLED = True
TERRAIN_GRID_ENABLED = True
MESH_EDGES_ENABLED = True

# (column, row): the house fits entirely inside its level terrain cell.
HOUSE_CELLS = ((5, 3), (7, 3), (4, 6), (6, 6), (5, 9), (7, 9), (9, 9))
FOLIAGE_CELLS = (
    tuple((1, row) for row in (5, 7, 9, 11))
    + tuple((11, row) for row in (1, 3, 5, 7, 9, 11))
)
FOREST_CELLS = frozenset(((1, 5), (11, 3), (11, 9)))
MEADOW_MATERIALS = tuple(
    SolidMaterial(fill=color, outline=None, shaded=True)
    for color in ((101, 145, 72), (112, 153, 80), (91, 136, 67), (125, 156, 85))
)
ROAD_MATERIAL = SolidMaterial(fill=(164, 147, 119), outline=None, shaded=True)
WATER_MATERIALS = tuple(
    SolidMaterial(fill=color, outline=None, shaded=False)
    for color in ((32, 99, 130), (38, 116, 145), (49, 133, 155))
)
TERRACE_MATERIAL = SolidMaterial(fill=(137, 145, 101), outline=None, shaded=True)
WALL_MATERIALS = tuple(
    SolidMaterial(fill=color, outline=None, shaded=True)
    for color in ((187, 66, 47), (223, 217, 187), (204, 174, 110), (117, 152, 145))
)
ROOF_MATERIAL = SolidMaterial(fill=(67, 74, 79), outline=None, shaded=True)
ROOF_EDGES = MeshEdgeStyle(color=(37, 43, 44), thickness=-1.0, face_attached=True)
GRID_EDGES = MeshEdgeStyle(color=(71, 99, 60, 145), thickness=-1.0)
ROAD_EDGES = MeshEdgeStyle(color=(226, 212, 172), thickness=-1.5)
_FOLIAGE_TEXTURES: tuple[dcg.Texture, ...] = ()
SPRITE_WIDTH = 48
SPRITE_HEIGHT = 72


def effective_world_flags() -> dict[str, bool]:
    return {
        name: value for name, value in globals().items()
        if name.endswith("_ENABLED") and isinstance(value, bool)
    }


def relief_height(x: float, y: float) -> float:
    dx, dy = max(0.0, x - LAKE_SIZE), max(0.0, y - LAKE_SIZE)
    shore_blend = min(1.0, max(dx, dy) / 40.0)
    return 0.08 * dx + HILL_GRADE * dy + 4 * math.sin(x * 0.03) * math.sin(y * 0.024) * shore_blend


def road_height(y: float) -> float:
    return HILL_GRADE * max(0.0, y - LAKE_SIZE)


def cell_indices(column: int, row: int) -> tuple[int, int, int, int]:
    a = row * 13 + column
    return a, a + 1, a + 14, a + 13


def terrain_vertices() -> tuple[Vec3, ...]:
    vertices = [
        (column * CELL_SIZE, row * CELL_SIZE, relief_height(column * CELL_SIZE, row * CELL_SIZE))
        for row in range(13) for column in range(13)
    ]
    # Grade the entire road first; adjoining house pads match its downhill edge.
    for column, row in ROAD_CELLS:
        for index in cell_indices(column, row):
            x, y, _z = vertices[index]
            vertices[index] = (x, y, road_height(y))
    for column, row in HOUSE_CELLS if HOUSES_ENABLED else ():
        height = road_height((row + 1) * CELL_SIZE)
        for index in cell_indices(column, row):
            x, y, _z = vertices[index]
            vertices[index] = (x, y, height)
    for column, row in FOLIAGE_CELLS if FOLIAGE_ENABLED else ():
        indices = cell_indices(column, row)
        height = sum(vertices[index][2] for index in indices) / 4
        for index in indices:
            x, y, _z = vertices[index]
            vertices[index] = (x, y, height)
    return tuple(vertices)


def is_water_cell(column: int, row: int) -> bool:
    return WATER_ENABLED and column * CELL_SIZE < LAKE_SIZE and row * CELL_SIZE < LAKE_SIZE


def build_floor() -> tuple[TriangleMesh3D, ...]:
    vertices = terrain_vertices()
    meshes = []
    for row in range(12):
        for column in range(12):
            points = tuple(vertices[index] for index in cell_indices(column, row))
            material = MEADOW_MATERIALS[(column + row * 3) % len(MEADOW_MATERIALS)]
            water = is_water_cell(column, row)
            road = ROAD_ENABLED and (column, row) in ROAD_CELLS
            if water:
                material = WATER_MATERIALS[min(2, column + row)]
            elif road:
                material = ROAD_MATERIAL
            elif HOUSES_ENABLED and (column, row) in HOUSE_CELLS:
                material = TERRACE_MATERIAL
            sides = ("grid",) * 4 if TERRAIN_GRID_ENABLED and not water else (None,) * 4
            if road:
                neighbors = ((column, row - 1), (column + 1, row),
                             (column, row + 1), (column - 1, row))
                sides = tuple(None if neighbor in ROAD_CELLS else "road" for neighbor in neighbors)
            meshes.append(TriangleMesh3D.from_quads(
                points, ((0, 1, 2, 3),), material,
                quad_edge_classes=(sides,),
                edge_styles={"grid": GRID_EDGES, "road": ROAD_EDGES},
                cull_back_faces=False,
            ))
    return tuple(meshes)


def build_terrain_surface() -> MeshTerrainSurface:
    vertices = terrain_vertices()
    triangles = []
    for row in range(12):
        for column in range(12):
            if is_water_cell(column, row):
                continue
            a, b, c, d = cell_indices(column, row)
            triangles.extend(((a, b, c), (a, c, d)))
    return MeshTerrainSurface(vertices, tuple(triangles))


def cell_center(column: int, row: int, vertices: tuple[Vec3, ...]) -> Vec3:
    points = tuple(vertices[index] for index in cell_indices(column, row))
    return (
        sum(p[0] for p in points) / 4,
        sum(p[1] for p in points) / 4,
        sum(p[2] for p in points) / 4,
    )


def add_house(scene: Scene3D, center: Vec3, index: int) -> None:
    x, y, ground_z = center
    height = 12.0 if index != 6 else 20.0
    top = ground_z + 0.2 + height
    scene.add(Box3D(
        center=(x, y, ground_z + 0.2), size=(14.0, 14.0, height),
        material=WALL_MATERIALS[index % len(WALL_MATERIALS)],
    ))
    z = top + 0.2
    scene.add(TriangleMesh3D(
        vertices=((x - 7, y - 7, z), (x + 7, y - 7, z),
                  (x + 7, y + 7, z), (x - 7, y + 7, z),
                  (x - 7, y, z + 6), (x + 7, y, z + 6)),
        triangles=((0, 1, 5), (0, 5, 4), (3, 5, 2), (3, 4, 5), (0, 4, 3), (1, 2, 5)),
        material=ROOF_MATERIAL, edges=ROOF_EDGES if MESH_EDGES_ENABLED else None,
    ))


def foliage_pixels(kind: int) -> bytearray:
    """Transparent pixel art: broadleaf tree, pine, or flowering shrub."""
    pixels = bytearray(SPRITE_WIDTH * SPRITE_HEIGHT * 4)
    for y in range(SPRITE_HEIGHT):
        for x in range(SPRITE_WIDTH):
            dx = x - (SPRITE_WIDTH - 1) / 2
            color = None
            if kind < 2 and y >= 38 and abs(dx) < 2.5:
                color = (104, 73, 43, 255)
            shade = (x * 13 + y * 7) % 27
            if kind == 0:
                canopy = ((dx + 8) / 14) ** 2 + ((y - 28) / 20) ** 2 < 1
                canopy |= ((dx - 8) / 13) ** 2 + ((y - 25) / 21) ** 2 < 1
                if canopy:
                    color = (43 + shade, 102 + shade, 39 + shade // 2, 255)
            elif kind == 1:
                if any(top <= y <= top + 25 and abs(dx) < (y - top) * 0.65 + 1
                       for top in (3, 16, 29)):
                    color = (27 + shade // 2, 79 + shade, 53 + shade // 2, 255)
            elif (dx / 22) ** 2 + ((y - 49) / 22) ** 2 < 1:
                color = (65 + shade, 119 + shade, 43, 255)
                if (x * 17 + y * 29) % 47 < 3:
                    color = (233, 207, 124, 255)
            if color is not None:
                offset = (y * SPRITE_WIDTH + x) * 4
                pixels[offset:offset + 4] = bytes(color)
    return pixels


def create_road_texture(context: dcg.Context) -> None:
    global _FOLIAGE_TEXTURES
    textures = []
    if FOLIAGE_ENABLED:
        for kind in range(3):
            texture = dcg.Texture(context)
            texture.nearest_neighbor_upsampling = True
            texture.set_value(memoryview(foliage_pixels(kind)).cast(
                "B", shape=(SPRITE_HEIGHT, SPRITE_WIDTH, 4),
            ))
            textures.append(texture)
    _FOLIAGE_TEXTURES = tuple(textures)


def foliage_instances(vertices: tuple[Vec3, ...]) -> tuple[tuple[int, Vec3, tuple[float, float]], ...]:
    instances = []
    tree_scales = (0.65, 0.85, 1.05, 1.35)
    shrub_scales = (0.7, 1.0, 1.3, 1.6)
    for index, (column, row) in enumerate(FOLIAGE_CELLS):
        x, y, z = cell_center(column, row, vertices)
        if (column, row) in FOREST_CELLS:
            for row_slot, dy in enumerate((-6, 0, 6)):
                for column_slot, dx in enumerate((-6, 0, 6)):
                    scale = tree_scales[(index + row_slot + column_slot) % len(tree_scales)]
                    kind = (index + row_slot + column_slot) % 2
                    instances.append((kind, (x + dx, y + dy, z + 0.2), (3.8 * scale, 24 * scale)))
            for dx, dy in ((-3, -3), (3, -3), (-3, 3), (3, 3)):
                instances.append((2, (x + dx, y + dy, z + 0.2), (2.2, 2.0)))
            continue
        for slot, (dx, dy) in enumerate(((-4, -4), (4, 4))):
            scale = tree_scales[(index + slot * 2) % len(tree_scales)]
            instances.append(((index + slot) % 2, (x + dx, y + dy, z + 0.2), (6 * scale, 20 * scale)))
        for slot, (dx, dy) in enumerate(((5, -5), (-5, 5))):
            scale = shrub_scales[(index + slot) % len(shrub_scales)]
            instances.append((2, (x + dx, y + dy, z + 0.2), (4 * scale, 3 * scale)))
    return tuple(instances)


def add_foliage(scene: Scene3D, vertices: tuple[Vec3, ...]) -> None:
    if not _FOLIAGE_TEXTURES:
        raise RuntimeError("Create hillside foliage textures before building the scene")
    for kind, anchor, size in foliage_instances(vertices):
        scene.add(Billboard3D(
            anchor=anchor, world_size=size,
            material=AnimatedImageMaterial(
                frames=(_FOLIAGE_TEXTURES[kind],), loop_seconds=1.0,
                projection_policy=AnimationProjection.OCCLUDABLE_WORLD,
                tessellation=1, shaded=False, outline=None,
            ),
        ))


def build_scene(road_texture: dcg.Texture | None = None) -> tuple[Scene3D, Box3D]:
    del road_texture
    scene = Scene3D(background=SKY_COLOR)
    for mesh in build_floor():
        scene.add(mesh)
    vertices = terrain_vertices()
    if HOUSES_ENABLED:
        for index, (column, row) in enumerate(HOUSE_CELLS):
            add_house(scene, cell_center(column, row, vertices), index)
    if FOLIAGE_ENABLED:
        add_foliage(scene, vertices)
    support = build_terrain_surface().sample(*AVATAR_START_XY)
    if support is None:
        raise ValueError("Hillside avatar must start on land")
    avatar = Box3D(
        center=support.position, size=(AVATAR_SIZE, AVATAR_SIZE, AVATAR_HEIGHT),
        material=SolidMaterial(fill=(250, 200, 74), outline=(65, 49, 30), shaded=True),
    )
    scene.add(avatar)
    return scene, avatar


def build_collision_world() -> CollisionWorld:
    collisions = CollisionWorld(gap=COLLISION_GAP)
    collisions.add(
        "hillside terrain", AabbFootprint(0, 0, WORLD_W, WORLD_H),
        role=TraversalRole.TRAVERSABLE, terrain=build_terrain_surface(),
    )
    if WATER_ENABLED:
        collisions.add("lake", AabbFootprint(0, 0, LAKE_SIZE, LAKE_SIZE))
    vertices = terrain_vertices()
    if HOUSES_ENABLED:
        for index, (column, row) in enumerate(HOUSE_CELLS):
            x, y, _z = cell_center(column, row, vertices)
            collisions.add(f"house {index}", AabbFootprint.from_center(x, y, 14, 14))
    if FOLIAGE_ENABLED:
        for index, (kind, (x, y, _z), size) in enumerate(foliage_instances(vertices)):
            if kind < 2:
                trunk_width = size[0] * 0.2
                collisions.add(f"tree {index}", AabbFootprint.from_center(x, y, trunk_width, trunk_width))
    return collisions


def build_traversal_settings() -> TraversalSettings:
    return TraversalSettings(
        mode=TerrainMode.FOLLOW_SURFACE, max_slope_degrees=MAX_SLOPE_DEGREES,
        out_of_bounds_policy=OutOfBoundsPolicy.REJECT,
    )
