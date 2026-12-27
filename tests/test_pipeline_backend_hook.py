from __future__ import annotations

import copy
from dataclasses import asdict, replace
import gc
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import weakref

import dearcygui as dcg
import numpy as np
import pytest

from Animation.draw_in_window_3d_framework import (
    Box3D,
    Camera3D,
    CpuRenderer3D,
    FrameContext,
    MeshEdgeStyle,
    OverlapDepthSorter,
    Scene3D,
    SolidMaterial,
    StageMeasurements,
    TriangleMesh3D,
    Viewport,
)
from Animation.draw_in_window_3d_framework.renderer import PipelineOutput
from Animation.ported_demos import julia_pipeline_backend
from Animation.ported_demos import merge_pipeline_reports
from Animation.ported_demos import town_hot_reload_profiling as launcher
from Animation.ported_demos.julia_pipeline_backend import (
    KIND_LINE,
    KIND_POLYGON,
    KIND_PRE_OTHER,
    KIND_PRE_POLYGON,
    FramePacker,
    reference_pipeline,
)
from Animation.ported_demos.julia_pipeline_parity import (
    build_mixed_scene,
    drawing_signature,
    load_world,
)
from Animation.ported_demos.julia_static_cache import StaticPacketCache

CAMERAS = ((0.0, 52.0, 1.0), (147.0, 35.0, 2.0), (300.0, 62.0, 0.5))
REPO_ROOT = Path(__file__).resolve().parents[1]


class ReferenceBackend:
    """Pipeline backend that runs the pure-Python reference flow, so the hook can be tested without Julia."""

    def __init__(self, stage_durations_ns: dict[str, int] | None = None) -> None:
        self.calls = 0
        self.stage_durations_ns = stage_durations_ns or {}

    def run(self, renderer, packets, frame) -> PipelineOutput:
        self.calls += 1
        output = reference_pipeline(renderer, packets, frame)
        return replace(output, stage_durations_ns=self.stage_durations_ns)


class RaisingBackend:
    def __init__(self) -> None:
        self.calls = 0

    def run(self, renderer, packets, frame):
        self.calls += 1
        raise RuntimeError("julia exploded")


class DecliningBackend:
    def run(self, renderer, packets, frame):
        return None


def render(scene, camera: Camera3D, context: dcg.Context, renderer: CpuRenderer3D, measurements=None):
    drawing = dcg.DrawingList(context)
    stats = renderer.render(context, drawing, scene, camera, Viewport(900.0, 600.0), measurements=measurements)
    return stats, drawing_signature(drawing)


@pytest.fixture(scope="module")
def context() -> dcg.Context:
    return dcg.Context()


@pytest.fixture(scope="module")
def mixed_scene(context):
    return build_mixed_scene(context)


@pytest.fixture(scope="module")
def town(context):
    return load_world("town", context)


def test_scene_change_notifications_support_shared_objects_and_consumers():
    class Listener:
        def __init__(self):
            self.changes = []

        def changed(self, item):
            self.changes.append(item)

    scene, other = Scene3D(), Scene3D()
    first, second, third = Listener(), Listener(), Listener()
    scene._subscribe_changes(first.changed)
    scene._subscribe_changes(second.changed)
    other._subscribe_changes(third.changed)
    box = Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3)))
    handle = scene.add(box)
    duplicate = scene.add(box)
    other_handle = other.add(box)
    assert scene.structure_revision == 2
    assert first.changes == [None, None]
    assert second.changes == [None, None]

    box.center = (1.0, 0.0, 0.0)
    box.visible = False
    assert scene.object_revision == 2
    assert other.object_revision == 2
    assert first.changes[-2:] == [box, box]
    assert second.changes[-2:] == [box, box]
    assert third.changes[-2:] == [box, box]

    scene.remove(handle)
    box.visible = True
    assert scene.object_revision == 3
    scene.remove(duplicate)
    other.remove(other_handle)
    box.center = (2.0, 0.0, 0.0)
    assert scene.object_revision == 3
    assert other.object_revision == 3


def test_mesh_edge_style_notifications_track_mapping_mutations():
    scene = Scene3D()
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),), material=SolidMaterial(fill=(1, 2, 3)),
    )
    scene.add(mesh)
    styles = mesh.edge_styles
    for mutate in (
        lambda: styles.__setitem__("edge", MeshEdgeStyle()),
        lambda: styles.update({"second": None}),
        lambda: styles.pop("second"),
        lambda: styles.setdefault("third", None),
        lambda: styles.__delitem__("third"),
        lambda: styles.clear(),
    ):
        before = scene.object_revision
        mutate()
        assert scene.object_revision == before + 1
    mesh.edge_styles = {}
    before = scene.object_revision
    styles["old"] = None
    assert scene.object_revision == before


@pytest.mark.parametrize("copier", [copy.copy, copy.deepcopy])
def test_copied_mesh_has_safe_change_tracking(copier):
    original_scene = Scene3D()
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),), material=SolidMaterial(fill=(1, 2, 3)),
        edge_classes=(("outline", "outline", "outline"),),
        edge_styles={"outline": MeshEdgeStyle(color=(1, 2, 3))},
    )
    original_scene.add(mesh)
    copied = copier(mesh)
    scene = Scene3D()
    scene.add(copied)
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    cache = StaticPacketCache()
    cache.collect(scene, frame)
    copied.edge_styles["outline"] = MeshEdgeStyle(color=(4, 5, 6))
    assert cache.collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame)
    before = original_scene.object_revision
    copied.visible = False
    assert original_scene.object_revision == before
    copied.visible = True
    assert cache.collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame)
    assert asdict(copied)["edge_styles"]["outline"]["color"] == (4, 5, 6)


def test_static_packet_cache_reuses_and_invalidates_objects(context):
    mixed_scene = build_mixed_scene(context)
    cache = StaticPacketCache()
    frame = FrameContext(Camera3D((0.0, 0.0, 20.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    first = cache.collect(mixed_scene, frame)
    first_mask = cache.static_mask
    second = cache.collect(mixed_scene, replace(frame, camera=replace(frame.camera, yaw_deg=90.0)))
    assert any(first_mask) and not all(first_mask)
    assert all(first[i] is second[i] for i, static in enumerate(first_mask) if static)
    assert any(first[i] != second[i] for i, static in enumerate(first_mask) if not static)

    box = next(item for item in mixed_scene.iter_visible() if type(item).__name__ == "Box3D")
    box.center = (box.center[0] + 1.0, *box.center[1:])
    changed = cache.collect(mixed_scene, frame)
    expected = CpuRenderer3D().collect_packets(mixed_scene, frame)
    assert changed == expected


def test_static_packing_reuses_buffers_and_updates_dynamic_packets(context, monkeypatch):
    monkeypatch.setattr(julia_pipeline_backend.JuliaRenderPipeline, "_initialize", lambda self: None)
    backend = julia_pipeline_backend.JuliaRenderPipeline(cache_static=True)
    renderer = CpuRenderer3D(pipeline_backend=backend)
    scene = build_mixed_scene(context)
    frame = FrameContext(Camera3D((0.0, 0.0, 20.0), 33.0, 35.0, 1.0), Viewport(900.0, 600.0))

    def pack():
        packets = renderer.collect_packets(scene, frame)
        cached = backend._pack(renderer, packets, frame)
        fresh = FramePacker().pack(renderer, packets, frame)
        for name in ("frame", "pkt_i", "pkt_f", "verts", "edges", "pre_screen"):
            np.testing.assert_array_equal(getattr(cached, name), getattr(fresh, name))
        assert cached.python_entries == fresh.python_entries
        assert cached.edge_meta == fresh.edge_meta
        assert cached.key_count == fresh.key_count
        return cached

    first = pack()
    assert pack() is first
    box = next(item for item in scene.iter_visible() if type(item).__name__ == "Box3D")
    box.center = (box.center[0] + 1.0, *box.center[1:])
    moved = pack()
    box.center = (box.center[0] + 1.0, *box.center[1:])
    assert pack() is moved
    frame = replace(frame, camera=replace(frame.camera, yaw_deg=147.0))
    pack()


def test_static_packing_rebuilds_when_dynamic_layout_changes(monkeypatch):
    class DynamicBoxes:
        visible = True

        def __init__(self):
            self.boxes = [
                Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3))),
            ]

        def collect(self, frame):
            for box in self.boxes:
                yield from box.collect(frame)

    monkeypatch.setattr(julia_pipeline_backend.JuliaRenderPipeline, "_initialize", lambda self: None)
    backend = julia_pipeline_backend.JuliaRenderPipeline(cache_static=True)
    renderer = CpuRenderer3D(pipeline_backend=backend)
    scene = Scene3D()
    scene.add(Box3D(center=(3.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(4, 5, 6))))
    dynamic = DynamicBoxes()
    scene.add(dynamic)
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))

    def verify():
        packets = renderer.collect_packets(scene, frame)
        assert packets == CpuRenderer3D().collect_packets(scene, frame)
        cached = backend._pack(renderer, packets, frame)
        fresh = FramePacker().pack(renderer, packets, frame)
        for name in ("frame", "pkt_i", "pkt_f", "verts", "edges", "pre_screen"):
            np.testing.assert_array_equal(getattr(cached, name), getattr(fresh, name))
        return cached

    first = verify()
    dynamic.boxes.append(dynamic.boxes[0])
    assert verify() is not first
    dynamic.visible = False
    verify()
    dynamic.visible = True
    verify()


def test_static_cache_tracks_direct_changes_visibility_and_scene_replacement():
    cache = StaticPacketCache()
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    scene = Scene3D()
    box = Box3D(center=(0.0, 0.0, 0.0), size=(5.0, 5.0, 5.0), material=SolidMaterial(fill=(1, 2, 3)))
    handle = scene.add(box)
    first = cache.collect(scene, frame)
    assert cache.collect(scene, frame)[0] is first[0]
    box.material = SolidMaterial(fill=(4, 5, 6))
    assert cache.collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame)
    box.visible = False
    assert cache.collect(scene, frame) == ()
    box.visible = True
    assert cache.collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame)
    scene.remove(handle)
    assert cache.collect(scene, frame) == ()
    replacement = Scene3D()
    replacement.add(box)
    assert cache.collect(replacement, frame) == CpuRenderer3D().collect_packets(replacement, frame)


def test_static_cache_detects_in_place_mesh_edge_style_change():
    cache = StaticPacketCache()
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    scene = Scene3D()
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)),
        triangles=((0, 1, 2),), material=SolidMaterial(fill=(1, 2, 3)),
        edge_classes=(("outline", "outline", "outline"),),
        edge_styles={"outline": MeshEdgeStyle(color=(1, 2, 3))},
    )
    scene.add(mesh)
    original = cache.collect(scene, frame)
    mesh.edge_styles["outline"] = MeshEdgeStyle(color=(4, 5, 6))
    changed = cache.collect(scene, frame)
    assert changed == CpuRenderer3D().collect_packets(scene, frame)
    assert original[0].face_edges[0][3].color == (1, 2, 3)
    assert changed[0].face_edges[0][3].color == (4, 5, 6)


def test_static_cache_avoids_rescanning_unchanged_world(monkeypatch):
    scene = Scene3D()
    material = SolidMaterial(fill=(1, 2, 3))
    scene.add(Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=material))
    avatar = Box3D(center=(2.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=material)
    scene.add(avatar)
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    cache = StaticPacketCache()
    cache.collect(scene, frame)
    avatar.center = (3.0, 0.0, 0.0)
    cache.collect(scene, frame)
    revision = cache.layout_revision

    def fail_scan(*args):
        raise AssertionError("unchanged static objects were scanned")

    monkeypatch.setattr(cache, "_signature", fail_scan)
    monkeypatch.setattr(scene, "iter_objects", fail_scan)
    avatar.center = (4.0, 0.0, 0.0)
    assert cache.collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame)
    assert cache.layout_revision == revision


def test_static_cache_falls_back_for_external_mutable_values():
    scene = Scene3D()
    center = [0.0, 0.0, 0.0]
    box = Box3D(center=center, size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3)))
    scene.add(box)
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    cache = StaticPacketCache()
    cache.collect(scene, frame)
    assert not any(cache.static_mask)
    center[0] = 4.0
    assert cache.collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame)


def test_static_cache_falls_back_after_external_mesh_mapping_replacement():
    scene = Scene3D()
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),), material=SolidMaterial(fill=(1, 2, 3)),
        edge_classes=(("outline", "outline", "outline"),),
        edge_styles={"outline": MeshEdgeStyle(color=(1, 2, 3))},
    )
    scene.add(mesh)
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    cache = StaticPacketCache()
    cache.collect(scene, frame)
    styles = {"outline": MeshEdgeStyle(color=(4, 5, 6))}
    mesh.edge_styles = styles
    cache.collect(scene, frame)
    styles["outline"] = MeshEdgeStyle(color=(7, 8, 9))
    assert cache.collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame)
    assert not any(cache.static_mask)


def test_independent_static_caches_observe_same_scene():
    scene = Scene3D()
    box = Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3)))
    scene.add(box)
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    caches = (StaticPacketCache(), StaticPacketCache())
    for cache in caches:
        cache.collect(scene, frame)
    box.center = (5.0, 0.0, 0.0)
    expected = CpuRenderer3D().collect_packets(scene, frame)
    for cache in caches:
        assert cache.collect(scene, frame) == expected


def test_cache_scene_switch_releases_old_scene():
    box = Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3)))
    scene = Scene3D()
    scene.add(box)
    old_scene = weakref.ref(scene)
    cache = StaticPacketCache()
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    cache.collect(scene, frame)
    assert asdict(scene)["background"] == scene.background
    cache.collect(Scene3D(), frame)
    del scene
    gc.collect()
    assert old_scene() is None
    box.center = (1.0, 0.0, 0.0)


def test_shallow_copied_scenes_keep_shared_membership_on_dynamic_path():
    original = Scene3D()
    box = Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3)))
    original.add(box)
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    cache = StaticPacketCache()
    cache.collect(original, frame)
    copied = copy.copy(original)
    copied.add(Box3D(center=(3.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=box.material))
    assert cache.collect(original, frame) == CpuRenderer3D().collect_packets(original, frame)
    assert not any(cache.static_mask)
    copied_cache = StaticPacketCache()
    copied_cache.collect(copied, frame)
    box.center = (2.0, 0.0, 0.0)
    assert copied_cache.collect(copied, frame) == CpuRenderer3D().collect_packets(copied, frame)


def test_deep_copied_scene_tracks_its_own_objects():
    original = Scene3D()
    original.add(Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3))))
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    original_cache = StaticPacketCache()
    original_cache.collect(original, frame)
    copied = copy.deepcopy(original)
    copied_cache = StaticPacketCache()
    copied_cache.collect(copied, frame)
    box = next(copied.iter_objects())
    box.center = (2.0, 0.0, 0.0)
    assert copied_cache.collect(copied, frame) == CpuRenderer3D().collect_packets(copied, frame)
    assert original.object_revision == 0
    assert copied.object_revision == 1


def test_custom_scene_visibility_uses_safe_dynamic_path():
    class FilteredScene(Scene3D):
        def iter_visible(self):
            return iter(())

    scene = FilteredScene()
    scene.add(Box3D(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), material=SolidMaterial(fill=(1, 2, 3))))
    frame = FrameContext(Camera3D((0.0, 0.0, 0.0), 0.0, 52.0, 1.0), Viewport(900.0, 600.0))
    assert StaticPacketCache().collect(scene, frame) == CpuRenderer3D().collect_packets(scene, frame) == ()


@pytest.mark.parametrize("yaw,pitch,zoom", CAMERAS)
def test_reference_pipeline_draws_exactly_what_the_python_path_draws(context, mixed_scene, yaw, pitch, zoom) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), yaw, pitch, zoom)
    plain_stats, plain_tree = render(mixed_scene, camera, context, CpuRenderer3D())
    backend = ReferenceBackend()
    piped_stats, piped_tree = render(mixed_scene, camera, context, CpuRenderer3D(pipeline_backend=backend))

    assert backend.calls == 1
    assert piped_tree == plain_tree
    for field in ("packet_count", "clipped_count", "projected_count", "emitted_count", "cycle_detected",
                  "styled_edge_segments", "styled_edge_lines"):
        assert getattr(piped_stats, field) == getattr(plain_stats, field), field


def test_reference_pipeline_matches_on_a_styled_edge_world(context, town) -> None:
    scene, avatar = town
    camera = Camera3D(avatar.center, 37.0, 35.0, 1.0)
    plain_stats, plain_tree = render(scene, camera, context, CpuRenderer3D())
    piped_stats, piped_tree = render(scene, camera, context, CpuRenderer3D(pipeline_backend=ReferenceBackend()))

    assert plain_stats.styled_edge_segments > 0
    assert piped_tree == plain_tree
    assert piped_stats.styled_edge_segments == plain_stats.styled_edge_segments


def test_backend_stage_durations_move_out_of_projection_clipping(context, mixed_scene) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), 0.0, 52.0, 1.0)
    ticks = iter(range(0, 10_000_000_000, 1_000_000))
    measurements = StageMeasurements(clock=lambda: next(ticks))
    backend = ReferenceBackend({"broad_phase": 300_000, "exact_tests": 200_000})
    render(mixed_scene, camera, context, CpuRenderer3D(pipeline_backend=backend), measurements)

    durations = measurements.durations_ns
    assert durations["broad_phase"] == 300_000
    assert durations["exact_tests"] == 200_000
    assert durations["projection_clipping"] > 0
    assert durations["node_creation"] > 0


def test_stage_reassignment_never_moves_more_than_was_measured() -> None:
    ticks = iter((0, 1_000, 2_000, 3_000, 4_000, 5_000))
    measurements = StageMeasurements(clock=lambda: next(ticks))
    measurements.measure("projection_clipping", lambda: None)
    before = sum(measurements.durations_ns.values())
    measurements.reassign("projection_clipping", "broad_phase", 10 ** 9)

    assert measurements.durations_ns["projection_clipping"] == 0
    assert measurements.durations_ns["broad_phase"] == before
    assert sum(measurements.durations_ns.values()) == before
    with pytest.raises(ValueError):
        measurements.reassign("projection_clipping", "not_a_stage", 1)


def test_failing_backend_falls_back_to_python_permanently(context, mixed_scene) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), 33.0, 35.0, 1.0)
    plain_stats, plain_tree = render(mixed_scene, camera, context, CpuRenderer3D())
    backend = RaisingBackend()
    renderer = CpuRenderer3D(pipeline_backend=backend)
    measurements = StageMeasurements()
    stats, tree = render(mixed_scene, camera, context, renderer, measurements)

    assert tree == plain_tree
    assert stats.emitted_count == plain_stats.emitted_count
    assert "RuntimeError: julia exploded" in renderer.pipeline_fallback_reason
    assert renderer.pipeline_backend is None
    assert measurements.durations_ns["projection_clipping"] > 0
    assert stats.projection_stats.backend == "python"
    assert "Julia pipeline disabled, using Python: RuntimeError: julia exploded" in stats.projection_stats.diagnostic

    later_stats, _ = render(mixed_scene, camera, context, renderer)
    assert backend.calls == 1
    assert "julia exploded" in later_stats.projection_stats.diagnostic


def test_backend_declining_a_frame_uses_python_and_stays_attached(context, mixed_scene) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), 33.0, 35.0, 1.0)
    _, plain_tree = render(mixed_scene, camera, context, CpuRenderer3D())
    backend = DecliningBackend()
    renderer = CpuRenderer3D(pipeline_backend=backend)
    _, tree = render(mixed_scene, camera, context, renderer)

    assert tree == plain_tree
    assert renderer.pipeline_backend is backend
    assert renderer.pipeline_fallback_reason == ""


def test_launcher_accepts_the_julia_flags() -> None:
    assert not launcher.parse_args([]).julia_pipeline
    assert launcher.parse_args(["--julia-pipeline"]).julia_threads is None
    args = launcher.parse_args(["--julia-pipeline", "--julia-threads", "4"])
    assert args.julia_pipeline and args.julia_threads == 4
    assert launcher.parse_args(["--julia-pipeline", "--julia-static-cache"]).julia_static_cache


@pytest.mark.parametrize(
    "argv",
    (
        ["--julia-threads", "4"],
        ["--julia-pipeline", "--julia-threads", "0"],
        ["--julia-static-cache"],
        ["--julia-pipeline", "--julia-static-cache", "--legacy-mesh-edges"],
        ["--julia-pipeline", "--taichi-exact-tests"],
        ["--julia-pipeline", "--taichi-projection"],
        ["--julia-pipeline", "--taichi-broad-phase"],
        ["--julia-pipeline", "--taichi-vulkan-float32"],
        ["--julia-pipeline", "--taichi-cpu-threads", "2"],
        ["--julia-pipeline", "--no-reuse-camera-transforms"],
    ),
)
def test_launcher_rejects_invalid_julia_combinations(argv) -> None:
    with pytest.raises(SystemExit):
        launcher.parse_args(argv)


@pytest.mark.parametrize("cache_static", [False, True])
def test_launcher_hands_the_julia_backend_to_the_ui(monkeypatch, cache_static) -> None:
    backend = SimpleNamespace(thread_count=3)
    seen: dict[str, object] = {}
    titles: list[str] = []
    context = SimpleNamespace(viewport=SimpleNamespace(initialize=lambda **kwargs: titles.append(kwargs["title"])), running=False)

    def create(threads: int, *, cache_static: bool = False):
        seen["threads"] = threads
        seen["cache_static"] = cache_static
        return backend

    def build_ui(_context, **kwargs):
        seen.update(kwargs)
        return object(), SimpleNamespace(shutdown=lambda: None)

    monkeypatch.setattr(launcher.dcg, "Context", lambda: context)
    monkeypatch.setattr(launcher, "create_julia_pipeline", create)
    monkeypatch.setattr(launcher, "build_ui", build_ui)
    argv = ["--julia-pipeline", "--julia-threads", "3"]
    if cache_static:
        argv.append("--julia-static-cache")
    launcher.main(argv=argv)
    assert seen["cache_static"] is cache_static

    assert seen["threads"] == 3
    assert seen["pipeline_backend"] is backend
    assert "Julia pipeline (3 thread(s))" in titles[0]


def test_launcher_reports_a_missing_julia_without_a_traceback(monkeypatch) -> None:
    monkeypatch.setattr(julia_pipeline_backend, "find_julia_executable", lambda: None)
    with pytest.raises(SystemExit) as exit_info:
        launcher.create_julia_pipeline(1)

    assert "Cannot start the Julia pipeline" in str(exit_info.value)
    assert "Julia was not found" in str(exit_info.value)


def test_launcher_announces_the_julia_version_and_warnings(monkeypatch, capsys) -> None:
    backend = SimpleNamespace(
        julia_version="9.9.9", thread_count=4, initialization_ns=2_500_000_000,
        compatibility_warning="Julia 9.9.9 is outside the range",
    )
    monkeypatch.setattr(julia_pipeline_backend, "JuliaRenderPipeline", lambda threads: backend)
    assert launcher.create_julia_pipeline(4) is backend
    captured = capsys.readouterr()

    assert "Julia 9.9.9 started with 4 thread(s) in 2.5 s" in captured.out
    assert "Julia 9.9.9 is outside the range" in captured.err
    assert "Ctrl-C will not raise KeyboardInterrupt" in captured.err


def test_single_thread_launch_is_quiet_on_stderr(monkeypatch, capsys) -> None:
    backend = SimpleNamespace(
        julia_version="1.11.9", thread_count=1, initialization_ns=1_000_000_000, compatibility_warning=None,
    )
    monkeypatch.setattr(julia_pipeline_backend, "JuliaRenderPipeline", lambda threads: backend)
    launcher.create_julia_pipeline(1)

    assert capsys.readouterr().err == ""


def test_compatibility_warning_names_versions_outside_the_required_range() -> None:
    pytest.importorskip("juliapkg")
    warning = julia_pipeline_backend.julia_compatibility_warning("0.6.0")

    assert warning is not None and "Julia 0.6.0" in warning
    assert julia_pipeline_backend.julia_compatibility_warning("1.11.9") is None
    assert julia_pipeline_backend.julia_compatibility_warning("not a version") is None


def synthetic_report(modes: dict[str, list[int]]) -> dict:
    return {
        "schema_version": 1, "timing_unit": "nanoseconds", "python_version": "3.x", "executable": "python",
        "repository_revision": "0" * 40, "worktree_dirty": False, "samples": 20, "warmups": 0,
        "logical_cpus": 1, "platform": "test",
        "modes": {
            name: {
                "threads": 1,
                "workloads": {"w": {
                    "parity": "passed",
                    "raw_samples_ns": [{"total_rebuild": total} for total in totals],
                    "median_stage_ms": {"total_rebuild": sorted(totals)[len(totals) // 2] / 1e6},
                }},
            }
            for name, totals in modes.items()
        },
    }


def test_merged_report_compares_each_backend_with_its_own_baseline(tmp_path) -> None:
    import json

    baseline = [1_000_000 * n for n in range(1, 21)]
    fast = [100_000 * n for n in range(1, 21)]
    path = tmp_path / "report.json"
    path.write_text(json.dumps(synthetic_report({"python": baseline, "julia-1t": fast})))
    merged = merge_pipeline_reports.merge_reports([path])
    (row,) = merged["rows"]

    assert row["mode"] == "julia-1t"
    assert row["speedup_vs_own_baseline"] == pytest.approx(10.0)
    assert row["baseline_p95_ms"] == 19.0 and row["p95_ms"] == pytest.approx(1.9)
    assert "| 19.00 | 1.90 |" in merge_pipeline_reports.render_markdown(merged)


def test_default_launch_never_imports_juliacall() -> None:
    code = "\n".join((
        "import sys",
        "from types import SimpleNamespace",
        "from Animation.ported_demos import town_hot_reload_profiling as launcher",
        "context = SimpleNamespace(viewport=SimpleNamespace(initialize=lambda **kwargs: None), running=False)",
        "launcher.dcg.Context = lambda: context",
        "launcher.build_ui = lambda _context, **kwargs: (object(), SimpleNamespace(shutdown=lambda: None))",
        "launcher.main(argv=[])",
        "assert 'juliacall' not in sys.modules",
        "assert 'Animation.ported_demos.julia_pipeline_backend' not in sys.modules",
    ))
    subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, check=True, timeout=120)


def test_packer_layout_covers_every_packet_kind(context, mixed_scene) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), 33.0, 35.0, 1.0)
    frame = FrameContext(camera, Viewport(900.0, 600.0))
    renderer = CpuRenderer3D(OverlapDepthSorter())
    packets = renderer.collect_packets(mixed_scene, frame)
    packed = FramePacker().pack(renderer, packets, frame)
    kinds = packed.pkt_i[:, 0]

    assert packed.pkt_i.dtype == np.int32 and packed.pkt_f.dtype == np.float64
    assert packed.pkt_i.shape[0] == packed.pkt_f.shape[0] == len(packets)
    assert packed.verts.shape[1] == 3 and packed.edges.shape[1] == 3 and packed.pre_screen.shape[1] == 2
    for kind in (KIND_POLYGON, KIND_LINE, KIND_PRE_POLYGON, KIND_PRE_OTHER):
        assert np.any(kinds == kind), kind
    julia_owned = np.isin(kinds, (KIND_POLYGON, KIND_LINE))
    assert set(packed.python_entries) == set(np.flatnonzero(~julia_owned & (kinds != 0)).tolist()) | {
        index for index, packet in enumerate(packets) if packet.kind == "stream"
    }
    assert int(packed.pkt_i[:, 3].sum()) == len(packed.verts)
    for row in packed.pkt_i[julia_owned]:
        assert 0 <= row[2] and row[2] + row[3] <= len(packed.verts)
