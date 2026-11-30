from __future__ import annotations

import math

import dearcygui as dcg
import pytest

from Animation.draw_in_window_3d_framework import (
    AabbFootprint, Billboard3D, Box3D, Camera3D, CpuRenderer3D, OverlapDepthSorter,
)
from Animation.draw_in_window_3d_framework.math3d import Viewport
from Animation.draw_in_window_3d_framework.scene import FrameContext
from Animation.ported_demos import hillside_town_hot_reload_world as town
from Animation.ported_demos import town_hot_reload as host


def test_ground_partition_has_flat_corner_water_and_continuous_switchbacks() -> None:
    floor = town.build_floor()
    area = 0.0
    for mesh in floor:
        for triangle in mesh.triangles:
            a, b, c = (mesh.vertices[index] for index in triangle)
            area += ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2
        if mesh.material in town.WATER_MATERIALS:
            assert all(z == 0 for _x, _y, z in mesh.vertices)
    assert area == pytest.approx(town.WORLD_W * town.WORLD_H)
    road = [mesh for mesh in floor if mesh.material is town.ROAD_MATERIAL]
    assert road
    for mesh in road:
        for _x, y, z in mesh.vertices:
            assert z == pytest.approx(town.road_height(y))
        a, b, c, d = mesh.vertices
        assert a[2] + c[2] == pytest.approx(b[2] + d[2])
    traverses = [(a, b) for a, b in zip(town.ROAD_PATH, town.ROAD_PATH[1:]) if a[1] == b[1]]
    assert len(traverses) == 3
    assert all(abs(b[0] - a[0]) >= 120 for a, b in traverses)
    assert [b[0] > a[0] for a, b in traverses] == [True, False, True]
    for column, row in town.HOUSE_CELLS:
        assert (column, row + 1) in town.ROAD_CELLS
        points = [town.terrain_vertices()[index] for index in town.cell_indices(column, row)]
        assert len({point[2] for point in points}) == 1
        assert points[0][2] == pytest.approx(town.road_height(points[2][1]))
    terrain = town.build_terrain_surface()
    assert terrain.sample(30, 30) is None
    assert terrain.sample(120, 220).height - terrain.sample(120, 20).height > 30
    assert all(0 <= z <= 60 for _x, _y, z in terrain.vertices)
    water_area = sum(
        town.CELL_SIZE ** 2 for mesh in floor if mesh.material in town.WATER_MATERIALS
    )
    assert water_area >= 6400


def test_terraces_keep_houses_and_foliage_above_the_rendered_terrain() -> None:
    prepared = host.build_world(dcg.Context(), host.load_world_candidate(town))
    frame = FrameContext(Camera3D(prepared.avatar.center, 0, 52, 3.5), Viewport(900, 600))
    for obj in prepared.scene.iter_visible():
        if isinstance(obj, Box3D) and obj is not prepared.avatar:
            x, y, z = obj.center
            for dx in (-7, 0, 7):
                for dy in (-7, 0, 7):
                    assert z - prepared.terrain.sample(x + dx, y + dy).height == pytest.approx(0.2)
        elif isinstance(obj, Billboard3D):
            for yaw in range(0, 360, 15):
                frame = FrameContext(Camera3D(prepared.avatar.center, yaw, 52, 3.5), frame.viewport)
                packet = next(iter(obj.collect(frame)))
                for x, y, z in packet.points:
                    assert z >= prepared.terrain.sample(x, y).height + 0.2 - 1e-7


def test_movement_follows_road_and_blocks_lake_houses_and_trunks() -> None:
    collisions = town.build_collision_world()
    settings = town.build_traversal_settings()
    heights = []
    terrain = town.build_terrain_surface()
    for start, end in zip(town.ROAD_PATH, town.ROAD_PATH[1:]):
        steps = int((abs(end[0] - start[0]) + abs(end[1] - start[1])) / town.GRID_STEP)
        for step in range(steps + 1):
            t = step / steps
            x = start[0] * (1 - t) + end[0] * t
            y = start[1] * (1 - t) + end[1] * t
            resolution = collisions.resolve_movement(
                AabbFootprint.from_center(x, y, town.AVATAR_SIZE, town.AVATAR_SIZE),
                x=x, y=y, settings=settings,
            )
            assert resolution.accepted
            assert resolution.position[2] == pytest.approx(terrain.sample(x, y).height)
            assert math.degrees(math.acos(resolution.support.normal[2])) < 20
            heights.append(resolution.position[2])
    assert max(heights) - min(heights) > 30
    for x, y in ((30, 30), (110, 70), (26, 106)):
        assert not collisions.resolve_movement(
            AabbFootprint.from_center(x, y, 4, 4), x=x, y=y, settings=settings,
        ).accepted


def test_forest_groves_are_denser_than_surrounding_foliage() -> None:
    prepared = host.build_world(dcg.Context(), host.load_world_candidate(town))
    trees = [
        obj for obj in prepared.scene.iter_visible()
        if isinstance(obj, Billboard3D) and obj.material.frames[0] in prepared.module._FOLIAGE_TEXTURES[:2]
    ]
    dense_patches = 0
    for column, row in town.FOLIAGE_CELLS:
        bounds = AabbFootprint(
            column * town.CELL_SIZE, row * town.CELL_SIZE,
            (column + 1) * town.CELL_SIZE, (row + 1) * town.CELL_SIZE,
        )
        patch = [tree for tree in trees if bounds.contains_point(*tree.anchor[:2])]
        if len(patch) >= 8:
            dense_patches += 1
            for tree in patch:
                nearest = min(
                    math.dist(tree.anchor[:2], other.anchor[:2])
                    for other in patch if other is not tree
                )
                assert nearest <= 6.1
        else:
            assert len(patch) == 2
    assert dense_patches == 3


def test_sprite_reload_replaces_resources_and_disabled_groups_leave_no_colliders(monkeypatch) -> None:
    context = dcg.Context()
    load_candidate = host.load_world_candidate
    controller = host.build_ui(context, world_module=town)
    try:
        original = controller.world_module
        textures = original._FOLIAGE_TEXTURES
        generation = controller.scene_generation
        controller.reload_world()
        assert controller.scene_generation == generation + 1
        assert controller.world_module is not original
        assert all(a is not b for a, b in zip(textures, controller.world_module._FOLIAGE_TEXTURES))
        sprites = [obj for obj in controller.viewport.scene.iter_visible() if isinstance(obj, Billboard3D)]
        assert len(sprites) >= 40
        trees = [obj for obj in sprites if obj.material.frames[0] in controller.world_module._FOLIAGE_TEXTURES[:2]]
        shrubs = [obj for obj in sprites if obj not in trees]
        assert max(obj.world_size[1] for obj in trees) / min(obj.world_size[1] for obj in trees) >= 2
        assert len({obj.world_size for obj in trees}) >= 4
        assert len({obj.world_size for obj in shrubs}) >= 4
        trunks = [collider for collider in controller.collisions.colliders if str(collider.owner).startswith("tree ")]
        assert len(trunks) == len(trees)
        assert all(
            any(collider.shape.contains_point(*tree.anchor[:2]) for collider in trunks)
            for tree in trees
        )
        assert all(obj.material.frames[0] in controller.world_module._FOLIAGE_TEXTURES for obj in sprites)

        candidate = load_candidate(town)
        candidate.FOLIAGE_ENABLED = candidate.HOUSES_ENABLED = candidate.WATER_ENABLED = False
        monkeypatch.setattr(host, "load_world_candidate", lambda _module: candidate)
        controller.reload_world()
        assert not controller.world_module._FOLIAGE_TEXTURES
        assert not any(isinstance(obj, Billboard3D) for obj in controller.viewport.scene.iter_visible())
        assert len(controller.collisions.colliders) == 1
        assert controller.terrain.sample(30, 30) is not None

        previous = controller.world_module
        previous_scene = controller.viewport.scene
        generation = controller.scene_generation
        candidate = load_candidate(town)
        candidate.AVATAR_START_XY = (30, 30)
        monkeypatch.setattr(host, "load_world_candidate", lambda _module: candidate)
        controller.reload_world()
        assert controller.world_module is previous
        assert controller.viewport.scene is previous_scene
        assert controller.scene_generation == generation
        assert "Reload failed" in controller.reload_status.value
    finally:
        controller.viewport.delete_item()


def test_hillside_camera_sweep_has_no_ordering_cycles() -> None:
    context = dcg.Context()
    prepared = host.build_world(context, host.load_world_candidate(town))
    drawing = dcg.DrawingList(context)
    renderer = CpuRenderer3D(sorter=OverlapDepthSorter(use_sweep_and_prune=True))
    try:
        for zoom in (1.0, 3.5):
            for pitch in (25, 52, 70):
                for yaw in range(0, 360, 15):
                    stats = renderer.render(
                        context, drawing, prepared.scene,
                        Camera3D(prepared.avatar.center, yaw, pitch, zoom), Viewport(900, 600),
                    )
                    assert not stats.cycle_detected, (zoom, pitch, yaw)
    finally:
        drawing.delete_item()
