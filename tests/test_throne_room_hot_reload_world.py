from __future__ import annotations

from itertools import combinations
from types import SimpleNamespace

import dearcygui as dcg
import pytest

from Animation.draw_in_window_3d_framework import (
    Box3D, Camera3D, CpuRenderer3D, GroundPlane3D, ImageMaterial, Line3D, LineRenderLayer, OverlapDepthSorter,
    TerrainMode, TraversalRole, TriangleMesh3D,
)
from Animation.draw_in_window_3d_framework.math3d import Viewport
from Animation.draw_in_window_3d_framework.scene import FrameContext
from Animation.ported_demos import throne_room_hot_reload_profiling as launcher
from Animation.ported_demos import throne_room_hot_reload_world as room
from Animation.ported_demos import town_hot_reload as host


def bounds(box: Box3D) -> tuple[tuple[float, float], ...]:
    x, y, z = box.center
    width, depth, height = box.size
    return ((x - width / 2, x + width / 2), (y - depth / 2, y + depth / 2), (z, z + height))


def test_geometry_clearance_grid_and_starting_position() -> None:
    scene, avatar = room.build_scene()
    boxes = [obj for obj in scene.iter_visible() if isinstance(obj, Box3D)]
    for first, second in combinations(boxes, 2):
        assert any(
            max(b_min - a_max, a_min - b_max) >= room.PART_GAP - 1e-7
            for (a_min, a_max), (b_min, b_max) in zip(bounds(first), bounds(second))
        ), (first.center, second.center)
    for mesh in (obj for obj in scene.iter_visible() if isinstance(obj, TriangleMesh3D)):
        for triangle in mesh.triangles:
            points = [mesh.vertices[index] for index in triangle]
            triangle_bounds = tuple((min(point[axis] for point in points), max(point[axis] for point in points)) for axis in range(3))
            for box in boxes:
                assert any(
                    max(b_min - a_max, a_min - b_max) >= room.PART_GAP - 1e-7
                    for (a_min, a_max), (b_min, b_max) in zip(triangle_bounds, bounds(box))
                ), (triangle_bounds, box.center)
    floors = [obj for obj in scene.iter_visible() if isinstance(obj, GroundPlane3D)]
    assert max(floor.bounds[2] for floor in floors) == 180.0
    assert max(floor.bounds[3] for floor in floors) == 270.0
    assert avatar.size == (4.0, 4.0, 5.5)
    assert sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in (floor.bounds for floor in floors)) == room.WORLD_W * room.WORLD_H
    assert all(not floor.material.line_occluder for floor in floors)
    lines = [obj for obj in scene.iter_visible() if isinstance(obj, Line3D)]
    assert all(line.render_layer is LineRenderLayer.UTILITY for line in lines)
    assert {(line.start[0], line.end[0]) for line in lines if line.start[1] == 0 and line.end[1] == room.WORLD_H} == {
        (x, x) for x in range(0, int(room.WORLD_W) + 1, int(room.GRID_STEP))
    }
    assert {(line.start[1], line.end[1]) for line in lines if line.start[0] == 0 and line.end[0] == room.WORLD_W} == {
        (y, y) for y in range(0, int(room.WORLD_H) + 1, int(room.GRID_STEP))
    } | {(room.WORLD_H, room.WORLD_H)}
    assert room.build_collision_world().first_blocker(
        room.AabbFootprint.from_center(*avatar.center[:2], room.AVATAR_SIZE, room.AVATAR_SIZE)
    ) is None


def test_feature_switches_keep_geometry_and_collisions_in_sync() -> None:
    candidate = host.load_world_candidate(room)
    candidate.PILLARS_ENABLED = candidate.THRONE_ENABLED = candidate.FLOOR_GRID_ENABLED = False
    candidate.WINDOWS_ENABLED = False
    candidate.ELEVATED_AREAS_ENABLED = candidate.DIVIDER_ENABLED = False
    candidate.RIGHT_WALL_ENABLED = candidate.FRONT_WALL_ENABLED = True
    scene, _ = candidate.build_scene()
    owners = {collider.owner for collider in candidate.build_collision_world().colliders}
    assert owners == {"back wall", "left wall", "right wall", "front wall"}
    assert len([obj for obj in scene.iter_visible() if isinstance(obj, Box3D)]) == 5
    assert not candidate.effective_world_flags()["FLOOR_GRID_ENABLED"]
    assert not any(
        isinstance(obj, Line3D) and obj.color == candidate.FLOOR_GRID_COLOR
        for obj in scene.iter_visible()
    )
    candidate.ROOM_ENABLED = False
    assert not any(candidate.effective_world_flags().values())
    assert not candidate.build_collision_world().colliders


def test_world_bundle_reload_and_blockers() -> None:
    context = dcg.Context()
    prepared = host.build_world(context, room)
    candidate = host.build_world(context, host.load_world_candidate(room))
    assert candidate.scene is not prepared.scene
    assert candidate.avatar is not prepared.avatar
    assert candidate.flags == prepared.flags
    for center, owner in ((room.PILLAR_CENTERS[0], "pillar 1"), (room.DAIS_CENTER, "throne dais")):
        footprint = room.AabbFootprint.from_center(*center, room.AVATAR_SIZE, room.AVATAR_SIZE)
        assert prepared.collisions.first_blocker(footprint).owner == owner
        assert not prepared.collisions.resolve_movement(
            footprint, x=center[0], y=center[1], settings=prepared.traversal,
        ).accepted


def test_wall_corners_and_widened_pillar_collisions() -> None:
    scene, _ = room.build_scene()
    boxes = [obj for obj in scene.iter_visible() if isinstance(obj, Box3D)]
    wall_boxes = [next(obj for obj in boxes if obj.center[:2] == center) for _, _, center, _ in room.WALL_SPECS[:2]]
    back, left = wall_boxes
    assert back.size == (180.0, 6.0, 96.0)
    assert bounds(back)[1][0] - bounds(left)[1][1] == pytest.approx(room.PART_GAP)
    pillar = next(obj for obj in boxes if obj.center[:2] == room.PILLAR_CENTERS[0] and obj.center[2] == room.PART_GAP)
    assert pillar.size[:2] == (21.0, 21.0)
    x, y = room.PILLAR_CENTERS[0]
    blocker = room.build_collision_world().first_blocker(room.AabbFootprint.from_center(x + 9.0, y, 1.0, 1.0))
    assert blocker is not None and blocker.owner == "pillar 1"


@pytest.mark.parametrize("zoom", [3.5, 6.0])
def test_night_windows_are_reloadable_and_follow_back_wall_switch(zoom: float) -> None:
    context = dcg.Context()
    prepared = host.build_world(context, room)
    windows = [
        obj for obj in prepared.scene.iter_visible()
        if isinstance(obj, Box3D) and obj.face_materials and isinstance(obj.face_materials[2], ImageMaterial)
    ]
    assert {window.center[0] for window in windows} == set(room.WINDOW_CENTERS)
    assert all(window.face_materials[2].texture is prepared.road_texture for window in windows)
    side_windows = [
        obj for obj in prepared.scene.iter_visible()
        if isinstance(obj, Box3D) and obj.face_materials and isinstance(obj.face_materials[3], ImageMaterial)
    ]
    assert {window.center[1] for window in side_windows} == set(room.SIDE_WINDOW_CENTERS)
    assert all(window.face_materials[3].texture is prepared.road_texture for window in side_windows)
    materials = [window.face_materials[2] for window in windows] + [window.face_materials[3] for window in side_windows]
    assert sum(all(uv[0] <= 0.5 for uv in material.uv_coordinates) for material in materials) == 1
    assert all(uv[0] >= 0.5 for window in side_windows for uv in window.face_materials[3].uv_coordinates)
    assert prepared.road_texture is not None
    candidate = host.load_world_candidate(room)
    assert candidate.create_road_texture(context) is not prepared.road_texture
    candidate.WINDOWS_ENABLED = False
    assert not candidate.effective_world_flags()["WINDOWS_ENABLED"]
    assert candidate.create_road_texture(context) is None
    candidate.WINDOWS_ENABLED = True
    candidate.BACK_WALL_ENABLED = False
    assert candidate.effective_world_flags()["WINDOWS_ENABLED"]
    assert candidate.create_road_texture(context) is not None
    scene, _ = candidate.build_scene()
    assert sum(isinstance(obj, Box3D) and bool(obj.face_materials) for obj in scene.iter_visible()) == len(room.SIDE_WINDOW_CENTERS)
    candidate.LEFT_WALL_ENABLED = False
    assert not candidate.effective_world_flags()["WINDOWS_ENABLED"]
    assert candidate.create_road_texture(context) is None
    scene, _ = candidate.build_scene()
    assert not any(isinstance(obj, Box3D) and obj.face_materials for obj in scene.iter_visible())

    drawing = dcg.DrawingList(context)
    try:
        camera = Camera3D(target=(90.0, 210.0, 0.0), yaw_deg=180, pitch_deg=52, zoom=zoom)
        stats = CpuRenderer3D().render(context, drawing, prepared.scene, camera, Viewport(900, 600))
        assert not stats.cycle_detected
        images = [
            child for parent in drawing.children
            for child in (parent.children if type(parent).__name__ == "DrawingClip" else [parent])
            if type(child).__name__ == "DrawImage"
        ]
        moon_images = [image for image in images if all(uv[0] <= 0.5 for uv in (image.uv1, image.uv2, image.uv3, image.uv4))]
        assert len(moon_images) == 6 ** 2
        assert len(images) >= 2 * 6 ** 2
    finally:
        drawing.delete_item()


def test_moonless_window_art_preserves_everything_except_the_moon() -> None:
    moon = room.window_texture_pixels(include_moon=True)
    night = room.window_texture_pixels(include_moon=False)
    changed = [index for index in range(0, len(moon), 4) if moon[index:index + 4] != night[index:index + 4]]
    assert changed
    assert all(moon[index:index + 4] == bytes((232, 224, 191, 255)) for index in changed)
    assert not any(night[index:index + 3] == bytes((232, 224, 191)) for index in range(0, len(night), 4))


@pytest.mark.parametrize("walkway", room.WALKWAYS)
def test_stairs_follow_the_visible_treads_to_their_landing(walkway) -> None:
    _name, x0, x1, y0, stair_end, gallery_end = walkway
    collisions = room.build_collision_world()
    settings = room.build_traversal_settings()
    x = (x0 + x1) * 0.5
    run = (stair_end - y0) / room.STAIR_STEPS
    for index in range(room.STAIR_STEPS):
        y = y0 + (index + 0.5) * run
        result = collisions.resolve_movement(
            room.AabbFootprint.from_center(x, y, room.AVATAR_SIZE, room.AVATAR_SIZE),
            x=x, y=y, settings=settings,
        )
        assert result.accepted
        assert result.position[2] == pytest.approx(room.GALLERY_HEIGHT * (index + 1) / room.STAIR_STEPS)
    y = stair_end + 4.0
    result = collisions.resolve_movement(
        room.AabbFootprint.from_center(x, y, room.AVATAR_SIZE, room.AVATAR_SIZE),
        x=x, y=y, settings=settings,
    )
    assert result.accepted and result.position[2] == pytest.approx(room.GALLERY_HEIGHT)
    assert settings.mode is TerrainMode.FOLLOW_SURFACE


def test_elevation_switch_replaces_support_rails_and_throne_height() -> None:
    candidate = host.load_world_candidate(room)
    scene, _ = candidate.build_scene()
    raised_dais = next(obj for obj in scene.iter_visible() if isinstance(obj, Box3D) and obj.center[:2] == room.DAIS_CENTER)
    candidate.ELEVATED_AREAS_ENABLED = False
    flat_scene, _ = candidate.build_scene()
    flat_dais = next(obj for obj in flat_scene.iter_visible() if isinstance(obj, Box3D) and obj.center[:2] == room.DAIS_CENTER)
    assert raised_dais.center[2] - flat_dais.center[2] == pytest.approx(room.GALLERY_HEIGHT)
    assert candidate.build_terrain_surface() is None
    assert not candidate.elevated_barrier_specs()
    assert not any(collider.role is TraversalRole.TRAVERSABLE for collider in candidate.build_collision_world().colliders)
    assert candidate.build_traversal_settings().mode is TerrainMode.FLAT


def test_divider_and_gallery_rails_block_edges_without_closing_the_center_aisle() -> None:
    collisions = room.build_collision_world()
    for x, y in ((40.5, 174.0), (27.75, 90.0), (90.0, 221.25)):
        assert collisions.first_blocker(room.AabbFootprint.from_center(x, y, room.AVATAR_SIZE, room.AVATAR_SIZE)) is not None
    assert collisions.first_blocker(room.AabbFootprint.from_center(90.0, 174.0, room.AVATAR_SIZE, room.AVATAR_SIZE)) is None
    candidate = host.load_world_candidate(room)
    candidate.DIVIDER_ENABLED = False
    assert not any(collider.owner in {"left divider", "right divider"} for collider in candidate.build_collision_world().colliders)


def test_controller_climbs_and_descends_the_throne_stairs() -> None:
    context = dcg.Context()
    controller = host.build_ui(context, world_module=room)
    try:
        controller.avatar.center = (63.0, 180.0, 0.0)
        for _step in range(12):
            controller.move_down()
        assert controller.avatar.center == pytest.approx((63.0, 228.0, room.GALLERY_HEIGHT))
        for _step in range(12):
            controller.move_up()
        assert controller.avatar.center == pytest.approx((63.0, 180.0, 0.0))
    finally:
        controller.viewport.delete_item()


@pytest.mark.parametrize("start_x", [14.0, 158.0])
def test_side_galleries_allow_two_grid_squares_of_lateral_movement(start_x: float) -> None:
    context = dcg.Context()
    controller = host.build_ui(context, world_module=room)
    try:
        controller.avatar.center = (start_x, 19.0, 0.0)
        for _step in range(21):
            controller.move_down()
        assert controller.avatar.center == pytest.approx((start_x, 103.0, room.GALLERY_HEIGHT))
        for _step in range(2):
            controller.move_right()
        assert controller.avatar.center == pytest.approx((start_x + 8.0, 103.0, room.GALLERY_HEIGHT))
        for _step in range(2):
            controller.move_left()
        assert controller.avatar.center == pytest.approx((start_x, 103.0, room.GALLERY_HEIGHT))
    finally:
        controller.viewport.delete_item()


@pytest.mark.parametrize(("start_x", "stair_x", "direction"), [(78.0, 66.0, -1), (102.0, 114.0, 1)])
def test_player_can_turn_from_the_aisle_into_both_throne_stairs(start_x: float, stair_x: float, direction: int) -> None:
    context = dcg.Context()
    controller = host.build_ui(context, world_module=room)
    try:
        controller.avatar.center = (start_x, 183.0, 0.0)
        for _step in range(3):
            controller._move(direction * room.GRID_STEP, 0.0)
        assert controller.avatar.center == pytest.approx((stair_x, 183.0, 0.0))
        for _step in range(11):
            controller.move_down()
        assert controller.avatar.center == pytest.approx((stair_x, 227.0, room.GALLERY_HEIGHT))
    finally:
        controller.viewport.delete_item()


def test_profiling_launcher_renders_and_reloads_world(monkeypatch: pytest.MonkeyPatch) -> None:
    context = dcg.Context()
    controller, panel = launcher.build_ui(context)
    try:
        assert controller.world_module is room
        center = (room.WORLD_W / 2, room.WORLD_H / 2, 0.0)
        assert controller.avatar.center == center
        assert controller.viewport.camera.target == center
        controller.set_yaw(SimpleNamespace(value=45.0))
        assert controller.viewport.camera.target == center
        stats = controller.viewport.render_now()
        assert not stats.cycle_detected
        original_scene = controller.viewport.scene
        original_texture = controller.road_texture
        original_terrain = controller.terrain
        generation = controller.scene_generation
        candidate = host.load_world_candidate(room)
        candidate.PILLARS_ENABLED = False
        candidate.ELEVATED_AREAS_ENABLED = False
        monkeypatch.setattr(host, "load_world_candidate", lambda _module: candidate)
        controller.reload_world()
        assert controller.scene_generation == generation + 1
        assert controller.viewport.scene is not original_scene
        assert controller.road_texture is not None and controller.road_texture is not original_texture
        assert not controller.effective_flags["PILLARS_ENABLED"]
        assert original_terrain is not None
        assert controller.terrain is controller.viewport.terrain is None
        assert not controller.effective_flags["ELEVATED_AREAS_ENABLED"]
        assert controller.traversal_settings.mode is TerrainMode.FLAT
        assert not any(collider.role is TraversalRole.TRAVERSABLE for collider in controller.collisions.colliders)
        assert not any(collider.owner.startswith("pillar") for collider in controller.collisions.colliders)
        assert not controller.viewport.render_now().cycle_detected
    finally:
        panel.shutdown()
        controller.viewport.delete_item()


@pytest.mark.parametrize("pitch", [0.0, 52.0, 78.0])
@pytest.mark.parametrize("zoom", [3.5, 12.0])
@pytest.mark.parametrize("target", [(90.0, 30.0), room.AVATAR_START_XY, (90.0, 210.0)])
def test_camera_rotation_preserves_depth_constraints(pitch: float, zoom: float, target: tuple[float, float]) -> None:
    context = dcg.Context()
    scene, _ = room.build_scene(room.create_road_texture(context))
    renderer = CpuRenderer3D()
    sorter = OverlapDepthSorter()
    for yaw in range(-180, 180, 30):
        frame = FrameContext(
            camera=Camera3D(target=(*target, 0.0), yaw_deg=yaw, pitch_deg=pitch, zoom=zoom),
            viewport=Viewport(900, 600),
        )
        entries, _ = renderer.project_packets(renderer.collect_packets(scene, frame), frame)
        result = sorter.sort(entries, frame)
        assert not result.cycle_detected, (pitch, zoom, yaw, target)
        candidates, _, _ = sorter.generate_candidates(entries)
        edges = sorter.test_overlaps(entries, candidates, frame)
        ranks = {entry.stable_index: index for index, entry in enumerate(result.entries)}
        assert all(ranks[entries[far].stable_index] < ranks[entries[near].stable_index] for far, near in edges)
