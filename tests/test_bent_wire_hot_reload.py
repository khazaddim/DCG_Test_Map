from __future__ import annotations

from dataclasses import replace
from collections import Counter
import math
from pathlib import Path
from types import ModuleType, SimpleNamespace

import dearcygui as dcg
import pytest

from Animation.draw_in_window_3d_framework import (
    Box3D, Camera3D, CpuRenderer3D, DrawInWindow3D, OverlapDepthSorter, TriangleMesh3D,
)
from Animation.draw_in_window_3d_framework.math3d import Viewport, cross, dot, subtract
from Animation.draw_in_window_3d_framework.scene import FrameContext
from Animation.ported_demos import bent_wire_hot_reload as host
from Animation.ported_demos import bent_wire_hot_reload_profiling as profiling_host
from Animation.ported_demos import bent_wire_hot_reload_world as world


@pytest.fixture
def controller():
    context = dcg.Context()
    prepared = host.build_world(world)
    viewport = DrawInWindow3D(
        context, width=900, height=600, scene=prepared.scene,
        camera=Camera3D(target=(0, 0, 0), yaw_deg=25, pitch_deg=52, zoom=5),
    )
    status = dcg.Text(context, value="")
    reload_status = dcg.Text(context, value="")
    result = host.HotReloadWireController(viewport, prepared, status, reload_status)
    yield result
    viewport.delete_item()
    status.delete_item()
    reload_status.delete_item()


def test_profiling_layout_keeps_model_and_panel_as_separate_windows(tmp_path) -> None:
    context = dcg.Context()
    controller, panel = profiling_host.build_ui(context, output_directory=tmp_path)
    window = controller.viewport.parent.parent.parent
    try:
        assert not window.primary
        assert panel.window is not window
        assert panel.telemetry is controller.viewport.telemetry
        controller.render_if_needed()
        assert len(panel.telemetry.samples) == 1
    finally:
        panel.window.delete_item()
        window.delete_item()


def test_straight_stock_dimensions_and_centering() -> None:
    candidate = host.load_world_candidate(world)
    candidate.WIRE_LENGTH = 120.0
    candidate.WIRE_WIDTH = 6.0
    candidate.WIRE_THICKNESS = 3.0
    scene, wire = candidate.build_scene()
    assert tuple(scene.iter_visible()) == (wire,)
    assert wire.size == (120.0, 6.0, 3.0)
    assert wire.center == (0.0, 0.0, -1.5)
    assert world.WIRE_LENGTH == 100.0


def test_reload_reads_source_and_preserves_camera(controller, tmp_path) -> None:
    source = Path(world.__file__).read_text()
    path = tmp_path / "wire_world.py"
    path.write_text(source)
    module = ModuleType("wire_world")
    module.__file__ = str(path)
    controller.world = host.build_world(host.load_world_candidate(module))
    controller.viewport.scene = controller.world.scene
    before = controller.world
    camera = controller.viewport.camera
    path.write_text(source.replace("WIRE_LENGTH = 100.0", "WIRE_LENGTH = 150.0"))

    controller.reload_world()

    assert controller.world.module is not before.module
    assert controller.world.scene is not before.scene
    assert controller.world.wire is not before.wire
    assert controller.viewport.scene is controller.world.scene
    assert controller.world.wire.size == (150.0, 4.0, 2.0)
    assert before.module.WIRE_LENGTH == 100.0
    assert controller.viewport.camera == camera
    assert controller.scene_generation == 2
    controller.render_if_needed()
    assert controller.viewport.last_render_stats.emitted_count > 0


@pytest.mark.parametrize("edit", [
    "WIRE_LENGTH =",
    "WIRE_LENGTH = 999.0\nraise RuntimeError('broken edit')",
    "WIRE_WIDTH = -1.0",
    "WIRE_THICKNESS = float('nan')",
    "WIRE_LENGTH = float('inf')",
    "BEND_ANGLE_DEG = 100.0",
    "BEND_ANGLE_DEG = 90.0\nBEND_RADIUS = 80.0",
    "BEND_STEP_DEG = 0.0",
])
def test_failed_edit_preserves_complete_active_world(controller, tmp_path, edit) -> None:
    path = tmp_path / "wire_world.py"
    path.write_text(Path(world.__file__).read_text())
    module = ModuleType("wire_world")
    module.__file__ = str(path)
    controller.world = host.build_world(host.load_world_candidate(module))
    controller.viewport.scene = controller.world.scene
    controller.render_if_needed()
    before = controller.world
    camera = controller.viewport.camera
    revision = controller.viewport.last_render_revision
    path.write_text(Path(world.__file__).read_text() + "\n" + edit + "\n")

    controller.reload_world()

    assert controller.world is before
    assert before.module.WIRE_LENGTH == 100.0
    assert controller.viewport.scene is before.scene
    assert controller.viewport.camera == camera
    assert controller.scene_generation == 1
    assert controller.reload_status.value.startswith("Reload failed:")
    controller.render_if_needed()
    assert controller.viewport.last_render_revision == revision


def test_camera_callbacks_coalesce_until_render(controller) -> None:
    controller.render_if_needed()
    revision = controller.viewport.last_render_revision
    camera = controller.viewport.camera
    controller.set_yaw(SimpleNamespace(value=60.0))
    controller.set_pitch(SimpleNamespace(value=35.0))
    controller.set_zoom(SimpleNamespace(value=4.0))
    assert controller.viewport.camera == replace(camera, yaw_deg=60, pitch_deg=35, zoom=4)
    assert controller.viewport.last_render_revision == revision
    controller.render_if_needed()
    assert controller.viewport.last_render_revision == revision + 1
    assert not controller.viewport.last_render_stats.cycle_detected


def test_dimension_sliders_coalesce_and_preserve_camera_and_source_defaults(controller) -> None:
    controller.render_if_needed()
    revision = controller.viewport.last_render_revision
    before = controller.world
    camera = controller.viewport.camera
    controller.set_length(SimpleNamespace(value=140.0))
    controller.set_width(SimpleNamespace(value=8.0))
    controller.set_thickness(SimpleNamespace(value=5.0))
    controller.set_length(SimpleNamespace(value=160.0))
    assert controller.world is before
    assert controller.viewport.last_render_revision == revision

    controller.render_if_needed()

    assert controller.world.wire.size == (160, 8, 5)
    assert controller.world.wire.center == (0, 0, -2.5)
    assert controller.world.scene is not before.scene
    assert controller.world.module is before.module
    assert controller.world.module.WIRE_LENGTH == 100
    assert controller.world.module.WIRE_WIDTH == 4
    assert controller.world.module.WIRE_THICKNESS == 2
    assert controller.viewport.scene is controller.world.scene
    assert controller.viewport.camera == camera
    assert controller.scene_generation == 2
    assert controller.viewport.last_render_revision == revision + 1
    assert controller.viewport.last_render_stats.emitted_count > 0
    controller.render_if_needed()
    assert controller.viewport.last_render_revision == revision + 1


def test_reload_clears_live_and_pending_dimensions_and_synchronizes_sliders(controller) -> None:
    context = controller.viewport.context
    controller.dimension_sliders = [
        dcg.Slider(context, min_value=0.1, max_value=10.0, value=5.0)
        for _ in range(3)
    ]
    try:
        controller.set_length(SimpleNamespace(value=140.0))
        controller.render_if_needed()
        assert controller.dimension_sliders[0].value == 140
        assert controller.dimension_sliders[0].max_value >= 140
        controller.set_width(SimpleNamespace(value=9.0))
        controller.reload_world()
        controller.render_if_needed()
        assert controller.world.wire.size == (100, 4, 2)
        assert [slider.value for slider in controller.dimension_sliders] == [100, 4, 2]
        assert controller.scene_generation == 3
    finally:
        for slider in controller.dimension_sliders:
            slider.delete_item()


@pytest.mark.parametrize("value", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_live_dimensions_preserve_active_model_and_recover(controller, value) -> None:
    controller.render_if_needed()
    before = controller.world
    revision = controller.viewport.last_render_revision
    controller.set_thickness(SimpleNamespace(value=value))
    controller.render_if_needed()
    assert controller.world is before
    assert controller.viewport.scene is before.scene
    assert controller.scene_generation == 1
    assert controller.viewport.last_render_revision == revision
    assert controller.reload_status.value.startswith("Update failed:")

    controller.set_thickness(SimpleNamespace(value=3.0))
    controller.render_if_needed()
    assert controller.world.wire.size == (100, 4, 3)
    assert controller.world.wire.center == (0, 0, -1.5)
    assert controller.scene_generation == 2


@pytest.mark.parametrize(("angle_deg", "radius"), [(1.0, 4.0), (45.0, 12.0), (90.0, 4.0)])
def test_bend_preserves_section_radius_length_midpoint_and_deflection(angle_deg, radius) -> None:
    length, width, thickness = 100.0, 6.0, 3.0
    _, mesh = world.build_scene(
        length=length, width=width, thickness=thickness,
        bend_angle_deg=angle_deg, bend_radius=radius,
    )
    assert isinstance(mesh, TriangleMesh3D)
    centers = []
    for base in range(0, len(mesh.vertices), 4):
        ring = mesh.vertices[base:base + 4]
        assert math.dist(ring[0], ring[1]) == pytest.approx(width)
        assert math.dist(ring[2], ring[3]) == pytest.approx(width)
        assert math.dist(ring[1], ring[2]) == pytest.approx(thickness)
        assert dot(subtract(ring[1], ring[0]), subtract(ring[2], ring[1])) == pytest.approx(0)
        centers.append(tuple(sum(point[axis] for point in ring) / 4 for axis in range(3)))

    angle = math.radians(angle_deg)
    leg_length = (length - radius * angle) / 2
    assert math.dist(centers[0], centers[1]) == pytest.approx(leg_length)
    assert math.dist(centers[-2], centers[-1]) == pytest.approx(leg_length)
    assert sum(math.dist(a, b) for a, b in zip(centers, centers[1:])) == pytest.approx(
        length, rel=0.0002,
    )
    circle_center = (-radius * math.sin(angle / 2), radius * math.cos(angle / 2), 0)
    assert all(
        math.dist(center, circle_center) == pytest.approx(radius)
        for center in centers[1:-1]
    )
    assert centers[len(centers) // 2] == pytest.approx((0, 0, 0))
    incoming = subtract(centers[1], centers[0])
    outgoing = subtract(centers[-1], centers[-2])
    measured = math.degrees(math.acos(max(-1, min(1, dot(incoming, outgoing) / leg_length ** 2))))
    assert measured == pytest.approx(angle_deg)
    assert mesh.material.outline is None


@pytest.mark.parametrize("all_arc", [False, True])
def test_bend_mesh_is_closed_with_outward_winding_and_no_degenerate_triangles(all_arc) -> None:
    length = 10.0 * math.pi / 2 if all_arc else 100.0
    _, mesh = world.build_scene(length=length, bend_angle_deg=90, bend_radius=10)
    directed = Counter()
    volume = 0.0
    for triangle in mesh.triangles:
        a, b, c = (mesh.vertices[index] for index in triangle)
        normal = cross(subtract(b, a), subtract(c, a))
        assert dot(normal, normal) > 0
        volume += dot(a, cross(b, c)) / 6
        directed.update(zip(triangle, (triangle[1], triangle[2], triangle[0])))
    assert all(count == directed[(b, a)] == 1 for (a, b), count in directed.items())
    assert volume == pytest.approx(length * 4 * 2, rel=0.0005)


@pytest.mark.parametrize(("parameters", "message"), [
    ({"bend_angle_deg": -1}, "between 0 and 90"),
    ({"bend_angle_deg": 91}, "between 0 and 90"),
    ({"bend_angle_deg": float("nan")}, "between 0 and 90"),
    ({"bend_radius": 0}, "greater than zero"),
    ({"bend_angle_deg": 45, "bend_radius": 2}, "exceed half"),
    ({"bend_angle_deg": 90, "bend_radius": 80}, "arc exceeds"),
])
def test_invalid_bend_parameters_are_rejected(parameters, message) -> None:
    with pytest.raises(ValueError, match=message):
        world.build_scene(**parameters)


def test_live_bend_updates_coalesce_and_can_return_to_straight(controller) -> None:
    before = controller.world
    camera = controller.viewport.camera
    controller.set_bend_angle(SimpleNamespace(value=30.0))
    controller.set_bend_radius(SimpleNamespace(value=12.0))
    controller.set_width(SimpleNamespace(value=6.0))
    assert controller.world is before
    controller.render_if_needed()
    assert isinstance(controller.world.wire, TriangleMesh3D)
    assert controller.world.parameters == host.WireParameters(100, 6, 2, 30, 12, 3)
    assert controller.viewport.camera == camera
    assert controller.scene_generation == 2
    assert controller.world.module.BEND_ANGLE_DEG == 0
    assert controller.world.module.BEND_RADIUS == 10
    controller.set_thickness(SimpleNamespace(value=3.0))
    controller.render_if_needed()
    assert controller.world.parameters == host.WireParameters(100, 6, 3, 30, 12, 3)
    controller.set_bend_angle(SimpleNamespace(value=0.0))
    controller.render_if_needed()
    assert isinstance(controller.world.wire, Box3D)
    assert controller.world.wire.size == (100, 6, 3)
    assert controller.world.wire.center == (0, 0, -1.5)


def test_invalid_bend_restores_sliders_and_active_parameters(controller) -> None:
    context = controller.viewport.context
    controller.bend_sliders = [
        dcg.Slider(context, min_value=0, max_value=90, value=value) for value in (45.0, 2.0)
    ]
    try:
        controller.render_if_needed()
        before = controller.world
        controller.set_bend_angle(controller.bend_sliders[0])
        controller.set_bend_radius(controller.bend_sliders[1])
        controller.render_if_needed()
        assert controller.world is before
        assert controller.scene_generation == 1
        assert [slider.value for slider in controller.bend_sliders] == [0, 10]
        assert "exceed half" in controller.reload_status.value
    finally:
        for slider in controller.bend_sliders:
            slider.delete_item()


def test_reload_bend_defaults_replaces_live_parameters_and_synchronizes_sliders(controller, monkeypatch) -> None:
    context = controller.viewport.context
    controller.bend_sliders = [
        dcg.Slider(context, min_value=0, max_value=90, value=value) for value in (0.0, 10.0, 3.0)
    ]
    try:
        controller.set_bend_angle(SimpleNamespace(value=15.0))
        controller.render_if_needed()
        before = controller.world
        candidate = host.load_world_candidate(world)
        candidate.BEND_ANGLE_DEG = 60.0
        candidate.BEND_RADIUS = 8.0
        candidate.BEND_STEP_DEG = 30.0
        monkeypatch.setattr(host, "load_world_candidate", lambda _module: candidate)
        controller.set_bend_radius(SimpleNamespace(value=20.0))
        controller.set_mesh_step(SimpleNamespace(value=5.0))
        controller.reload_world()
        controller.render_if_needed()
        assert controller.world.module is candidate
        assert controller.world.scene is not before.scene
        assert controller.world.parameters == host.WireParameters(100, 4, 2, 60, 8, 30)
        assert [slider.value for slider in controller.bend_sliders] == [60, 8, 30]
        assert controller.scene_generation == 3
    finally:
        for slider in controller.bend_sliders:
            slider.delete_item()


@pytest.mark.parametrize(("angle", "step"), [(1, 3), (45, 3), (90, 3), (90, 45), (90, 1)])
def test_bend_camera_sweep_preserves_depth_constraints_without_cycles(angle, step) -> None:
    scene, _ = world.build_scene(bend_angle_deg=angle, bend_step_deg=step)
    renderer = CpuRenderer3D()
    sorter = OverlapDepthSorter()
    for pitch in (0, 52, 85):
        for width in (650, 900):
            for yaw in range(-180, 180, 15):
                frame = FrameContext(
                    camera=Camera3D(target=(0, 0, 0), yaw_deg=yaw, pitch_deg=pitch, zoom=5),
                    viewport=Viewport(width, 600),
                )
                entries, _ = renderer.project_packets(renderer.collect_packets(scene, frame), frame)
                result = sorter.sort(entries, frame)
                assert result.entries
                assert not result.cycle_detected, (angle, step, pitch, width, yaw)
                candidates, _, _ = sorter.generate_candidates(entries)
                edges = sorter.test_overlaps(entries, candidates, frame)
                ranks = {entry.stable_index: index for index, entry in enumerate(result.entries)}
                assert all(
                    ranks[entries[far].stable_index] < ranks[entries[near].stable_index]
                    for far, near in edges
                )


@pytest.mark.parametrize(("step", "triangle_count"), [(1.0, 740), (3.0, 260), (45.0, 36)])
def test_mesh_step_controls_primitive_count_without_changing_end_sections(step, triangle_count) -> None:
    _, baseline = world.build_scene(bend_angle_deg=90)
    _, mesh = world.build_scene(bend_angle_deg=90, bend_step_deg=step)
    assert len(mesh.triangles) == triangle_count
    assert mesh.vertices[:4] == baseline.vertices[:4]
    assert mesh.vertices[-4:] == baseline.vertices[-4:]
    centers = []
    for base in range(0, len(mesh.vertices), 4):
        ring = mesh.vertices[base:base + 4]
        assert math.dist(ring[0], ring[1]) == pytest.approx(4)
        assert math.dist(ring[1], ring[2]) == pytest.approx(2)
        centers.append(tuple(sum(point[axis] for point in ring) / 4 for axis in range(3)))
    assert centers[len(centers) // 2] == pytest.approx((0, 0, 0))
    edges = Counter(
        tuple(sorted(edge))
        for a, b, c in mesh.triangles
        for edge in ((a, b), (b, c), (c, a))
    )
    assert all(count == 2 for count in edges.values())


def test_live_mesh_step_coalesces_and_reports_actual_mesh_size(controller) -> None:
    camera = controller.viewport.camera
    controller.set_bend_angle(SimpleNamespace(value=90.0))
    controller.render_if_needed()
    before = controller.world
    revision = controller.viewport.last_render_revision
    controller.set_mesh_step(SimpleNamespace(value=15.0))
    controller.set_mesh_step(SimpleNamespace(value=45.0))
    assert controller.world is before
    controller.render_if_needed()
    assert len(controller.world.wire.triangles) == 36
    assert len(controller.world.wire.vertices) == 20
    assert controller.world.parameters.bend_step_deg == 45
    assert controller.world.module.BEND_STEP_DEG == 3
    assert controller.viewport.camera == camera
    assert controller.viewport.last_render_revision == revision + 1
    assert "20 vertices, 36 triangles" in controller.status.value
    assert controller.viewport.last_render_stats.emitted_count > 0


@pytest.mark.parametrize("step", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_mesh_step_preserves_parameters_and_resynchronizes_slider(controller, step) -> None:
    context = controller.viewport.context
    controller.bend_sliders = [
        dcg.Slider(context, min_value=0, max_value=90, value=value) for value in (0.0, 10.0, 3.0)
    ]
    try:
        controller.set_bend_angle(SimpleNamespace(value=90.0))
        controller.render_if_needed()
        before = controller.world
        generation = controller.scene_generation
        controller.set_mesh_step(SimpleNamespace(value=step))
        controller.render_if_needed()
        assert controller.world is before
        assert controller.scene_generation == generation
        assert controller.bend_sliders[2].value == 3
        assert "BEND_STEP_DEG" in controller.reload_status.value
        controller.set_mesh_step(SimpleNamespace(value=45.0))
        controller.render_if_needed()
        assert len(controller.world.wire.triangles) == 36
    finally:
        for slider in controller.bend_sliders:
            slider.delete_item()
