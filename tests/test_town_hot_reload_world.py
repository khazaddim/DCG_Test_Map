from __future__ import annotations

import math

import dearcygui as dcg
import pytest

from Animation.draw_in_window_3d_framework import Camera3D, CpuRenderer3D, OverlapDepthSorter, Scene3D
from Animation.draw_in_window_3d_framework.math3d import Viewport
from Animation.draw_in_window_3d_framework.scene import FrameContext
from Animation.ported_demos import town_hot_reload as host
from Animation.ported_demos import town_hot_reload_world as town


def test_extra_islands_are_distinct_and_follow_the_island_switch() -> None:
    world = host.load_world_candidate(town)
    scene, _ = world.build_scene()
    objects = list(scene.iter_visible())
    island_rocks = [obj for obj in objects if getattr(obj, "material", None) is world.FLOATING_ISLAND_ROCK_MATERIAL]
    boulders = [obj for obj in objects if getattr(obj, "material", None) is world.BOULDER_MATERIAL]
    assert len(island_rocks) == 1 + len(world.FLOATING_ISLAND_EXTRA_SPECS)
    assert len({spec[1] for spec in world.FLOATING_ISLAND_EXTRA_SPECS}) == len(world.FLOATING_ISLAND_EXTRA_SPECS)
    assert len({spec[2] for spec in world.FLOATING_ISLAND_EXTRA_SPECS}) == len(world.FLOATING_ISLAND_EXTRA_SPECS)
    assert len(boulders) == 1 + sum(len(spec[5]) for spec in world.FLOATING_ISLAND_EXTRA_SPECS)

    islands = [(world.FLOATING_ISLAND_CENTER, world.FLOATING_ISLAND_TOP_RADIUS)]
    for center, top_z, radius, depth, trees, rocks in world.FLOATING_ISLAND_EXTRA_SPECS:
        assert top_z - depth > world.TOWER_HEIGHT + world.TOWER_ROOF_HEIGHT
        assert trees and rocks
        assert all(math.hypot(*center_offset[:2]) < radius for center_offset in (*trees, *rocks))
        assert all(math.dist(center, other) > 1.22 * (radius + other_radius) for other, other_radius in islands)
        islands.append((center, radius))

    world.FLOATING_ISLAND_ENABLED = False
    scene, _ = world.build_scene()
    assert not any(
        getattr(obj, "material", None) is world.FLOATING_ISLAND_ROCK_MATERIAL
        for obj in scene.iter_visible()
    )
    assert sum(getattr(obj, "material", None) is world.BOULDER_MATERIAL for obj in scene.iter_visible()) == 1


def test_island_switch_applies_on_reload_without_changing_camera_or_collisions(monkeypatch) -> None:
    controller = host.build_ui(dcg.Context(), world_module=town)
    window = controller.viewport.parent.parent.parent
    try:
        previous_scene = controller.viewport.scene
        previous_camera = controller.viewport.camera
        previous_colliders = tuple(controller.collisions.colliders)
        candidate = host.load_world_candidate(town)
        candidate.FLOATING_ISLAND_ENABLED = False
        monkeypatch.setattr(host, "load_world_candidate", lambda _module: candidate)

        controller.reload_world()

        assert controller.viewport.scene is not previous_scene
        assert controller.scene_generation == 2
        assert not controller.effective_flags["FLOATING_ISLAND_ENABLED"]
        assert controller.viewport.camera == previous_camera
        assert tuple(controller.collisions.colliders) == previous_colliders
        assert not any(
            getattr(obj, "material", None) is candidate.FLOATING_ISLAND_ROCK_MATERIAL
            for obj in controller.viewport.scene.iter_visible()
        )
    finally:
        window.delete_item()


@pytest.mark.parametrize("spec", town.FLOATING_ISLAND_EXTRA_SPECS)
def test_extra_island_camera_sweep_respects_depth_order(spec) -> None:
    center, top_z, radius, depth, trees, boulders = spec
    scene = Scene3D()
    town.add_floating_island(
        scene, center, top_z, radius, depth, 3, 12,
        tree_specs=trees, boulder_specs=boulders, prop_z_offset=1.3,
    )
    renderer = CpuRenderer3D()
    sorter = OverlapDepthSorter()
    for pitch in (20, 52, 78):
        for yaw in range(0, 360, 45):
            frame = FrameContext(
                Camera3D(target=(*center, top_z), yaw_deg=yaw, pitch_deg=pitch, zoom=3.5),
                Viewport(900, 600),
            )
            entries, _ = renderer.project_packets(renderer.collect_packets(scene, frame), frame)
            result = sorter.sort(entries, frame)
            assert entries
            assert not result.cycle_detected, (center, pitch, yaw)
            candidates, _, _ = sorter.generate_candidates(entries)
            edges = sorter.test_overlaps(entries, candidates, frame)
            ranks = {entry.stable_index: index for index, entry in enumerate(result.entries)}
            assert all(
                ranks[entries[far].stable_index] < ranks[entries[near].stable_index]
                for far, near in edges
            )


def test_expanded_town_camera_sweep_has_no_depth_cycles() -> None:
    scene, avatar = town.build_scene()
    renderer = CpuRenderer3D()
    sorter = OverlapDepthSorter()
    for yaw in range(0, 360, 90):
        frame = FrameContext(
            Camera3D(target=avatar.center, yaw_deg=yaw, pitch_deg=52, zoom=3.5),
            Viewport(900, 600),
        )
        entries, _ = renderer.project_packets(renderer.collect_packets(scene, frame), frame)
        assert not sorter.sort(entries, frame).cycle_detected, yaw
