from __future__ import annotations

import math

import pytest

pytest.importorskip("taichi")

from Animation.draw_in_window_3d_framework import Camera3D, CpuRenderer3D, FrameContext, OverlapDepthSorter, SolidMaterial, Viewport
from Animation.draw_in_window_3d_framework.scene import (
    AnimationProjection,
    ImageMaterial,
    ProjectedRenderEntry,
    WorldRenderPacket,
)
from Animation.ported_demos.taichi_exact_backend import TaichiRuntime
from Animation.ported_demos import taichi_stage_backend
from Animation.ported_demos.taichi_stage_backend import TaichiBroadPhaseBackend, TaichiProjectionBackend


@pytest.fixture(scope="module")
def runtime():
    selected = TaichiRuntime(cpu_threads=1)
    if not selected.enabled:
        pytest.skip(selected.diagnostic)
    yield selected
    selected.evaluator.ti.reset()


def frame_and_world_point():
    viewport = Viewport(800.0, 600.0)
    camera = Camera3D((0.0, 0.0, 0.0), 0.0, 0.0, 1.0)
    frame = FrameContext(camera, viewport)
    distance = camera.distance(viewport)
    focal = camera.focal_length(viewport)

    def world(screen_x: float, screen_y: float, depth: float = 200.0):
        return (
            (screen_x - viewport.width * 0.5) * depth / focal,
            (screen_y - viewport.height * 0.5) * depth / focal,
            distance - depth,
        )

    return frame, world


def polygon_packet(points):
    return WorldRenderPacket(
        kind="polygon",
        points=tuple(points),
        material=SolidMaterial(fill=(120, 130, 140), shaded=False),
        cull_back_face=False,
    )


def test_taichi_projection_matches_python_across_clipping_and_degeneracy(runtime) -> None:
    frame, world = frame_and_world_point()
    packets = (
        polygon_packet((world(111.123, 101.456), world(145.321, 103.789),
                        world(141.678, 132.345), world(109.876, 128.765))),
        polygon_packet((world(-30.0, 120.0), world(70.0, 120.0),
                        world(70.0, 190.0), world(-30.0, 190.0))),
        polygon_packet((world(200.0, 180.0, 20.0), world(270.0, 180.0, 100.0),
                        world(270.0, 240.0, 100.0), world(200.0, 240.0, 20.0))),
        polygon_packet((world(300.0, 300.0), world(340.0, 300.0), world(380.0, 300.0))),
        polygon_packet((world(900.0, 100.0), world(940.0, 100.0),
                        world(940.0, 140.0), world(900.0, 140.0))),
    )
    python_renderer = CpuRenderer3D()
    python_entries, python_clipped = python_renderer.project_packets(packets, frame)
    taichi_renderer = CpuRenderer3D(projection_backend=TaichiProjectionBackend(runtime))
    taichi_entries, taichi_clipped = taichi_renderer.project_packets(packets, frame)

    assert taichi_renderer.last_projection_stats.accelerated_count > 0
    assert taichi_clipped == python_clipped
    assert [entry.stable_index for entry in taichi_entries] == [
        entry.stable_index for entry in python_entries
    ]
    for expected, actual in zip(python_entries, taichi_entries):
        assert expected.material == actual.material
        assert len(expected.points) == len(actual.points)
        assert len(expected.camera_points) == len(actual.camera_points)
        assert math.isclose(actual.average_depth, expected.average_depth, rel_tol=1e-10, abs_tol=1e-9)
        for expected_point, actual_point in zip(expected.points, actual.points):
            assert math.isclose(actual_point[0], expected_point[0], rel_tol=1e-10, abs_tol=1e-9)
            assert math.isclose(actual_point[1], expected_point[1], rel_tol=1e-10, abs_tol=1e-9)
        for expected_point, actual_point in zip(expected.camera_points, actual.camera_points):
            for expected_value, actual_value in zip(expected_point, actual_point):
                assert math.isclose(actual_value, expected_value, rel_tol=1e-10, abs_tol=1e-9)


def test_taichi_back_face_culling_matches_python_bitwise(runtime) -> None:
    frame, world = frame_and_world_point()
    eye = frame.eye

    def facing_packet(x: float, normal_sign: float, tilt: float = 0.0) -> WorldRenderPacket:
        points = (world(x, 100.0), world(x + 40.0, 100.0),
                  world(x + 40.0, 140.0), world(x, 140.0))
        center = tuple(sum(point[axis] for point in points) / 4.0 for axis in range(3))
        toward_eye = tuple(eye[axis] - center[axis] for axis in range(3))
        length = math.sqrt(sum(value * value for value in toward_eye))
        normal = tuple(normal_sign * value / length for value in toward_eye)
        if tilt:
            # Nearly edge-on: dot(normal, eye_vector) lands close to the 1e-6 threshold.
            normal = (normal[0] + tilt, normal[1], normal[2])
        return WorldRenderPacket(
            kind="polygon",
            points=points,
            material=SolidMaterial(fill=(120, 130, 140), shaded=False),
            normal=normal,
            cull_back_face=True,
        )

    packets = (
        facing_packet(100.0, 1.0),
        facing_packet(200.0, -1.0),
        facing_packet(300.0, 1e-9),
        facing_packet(400.0, 1.0, tilt=1e-12),
    )
    expected, expected_clipped = CpuRenderer3D().project_packets(packets, frame)
    renderer = CpuRenderer3D(projection_backend=TaichiProjectionBackend(runtime))
    actual, actual_clipped = renderer.project_packets(packets, frame)

    assert actual_clipped == expected_clipped
    assert [
        (entry.stable_index, entry.points, entry.camera_points, entry.average_depth)
        for entry in actual
    ] == [
        (entry.stable_index, entry.points, entry.camera_points, entry.average_depth)
        for entry in expected
    ]
    assert renderer.last_projection_stats.accelerated_count == len(packets)


def test_mixed_projection_packets_preserve_python_primitives_and_metadata(runtime) -> None:
    frame, world = frame_and_world_point()
    packets = (
        polygon_packet((world(111.123, 101.456), world(145.321, 103.789),
                        world(141.678, 132.345), world(109.876, 128.765))),
        WorldRenderPacket(
            kind="polygon",
            points=(world(500.0, 100.0), world(540.0, 100.0),
                    world(540.0, 140.0), world(500.0, 140.0)),
            material=ImageMaterial(texture=object()),
            image_clip_to_viewport=True,
            source_id=27,
        ),
        WorldRenderPacket(kind="line", points=(world(200.0, 200.0), world(260.0, 220.0))),
        WorldRenderPacket(kind="text", points=(world(300.0, 250.0),), text="marker", text_size=12.0),
        WorldRenderPacket(
            kind="polygon",
            points=(world(600.0, 200.0), world(640.0, 200.0),
                    world(640.0, 240.0), world(600.0, 240.0)),
            material=SolidMaterial(fill=(200, 80, 60), shaded=False),
            billboard=True,
            source_id=41,
        ),
        WorldRenderPacket(
            kind="stream",
            points=(),
            animation_projection=AnimationProjection.PREPROJECTED_BACKGROUND,
            stream_frame_count=1,
            stream_loop_seconds=1.0,
            cache_key="background-stream",
        ),
    )
    expected, expected_clipped = CpuRenderer3D().project_packets(packets, frame)
    renderer = CpuRenderer3D(projection_backend=TaichiProjectionBackend(runtime))
    actual, actual_clipped = renderer.project_packets(packets, frame)

    assert actual_clipped == expected_clipped
    assert [entry.stable_index for entry in actual] == [entry.stable_index for entry in expected]
    assert renderer.last_projection_stats.accelerated_count <= 1
    assert renderer.last_projection_stats.python_count == len(packets) - renderer.last_projection_stats.accelerated_count
    for baseline, projected in zip(expected, actual):
        assert baseline.kind == projected.kind
        assert baseline.material == projected.material
        assert baseline.source_id == projected.source_id
        assert baseline.billboard == projected.billboard
        assert baseline.cache_key == projected.cache_key


def test_empty_stage_batches_do_not_claim_acceleration(runtime) -> None:
    frame, _ = frame_and_world_point()
    projection = TaichiProjectionBackend(runtime).project((), frame)
    broad_phase = TaichiBroadPhaseBackend(runtime).generate(())

    assert projection.items == ()
    assert projection.diagnostics.backend == "python"
    assert projection.diagnostics.accelerated_count == 0
    assert broad_phase.pairs == ()
    assert broad_phase.diagnostics.backend == "python"
    assert broad_phase.diagnostics.accelerated_count == 0


def test_projection_kernel_failure_discards_partial_output(runtime, monkeypatch) -> None:
    frame, world = frame_and_world_point()
    packets = (
        polygon_packet((world(100.0, 100.0), world(140.0, 100.0), world(120.0, 140.0))),
        polygon_packet((world(180.0, 100.0), world(220.0, 100.0), world(200.0, 140.0))),
    )
    expected, expected_clipped = CpuRenderer3D().project_packets(packets, frame)
    renderer = CpuRenderer3D(projection_backend=TaichiProjectionBackend(runtime))
    backend = renderer.projection_backend

    class InjectedTaichiError(Exception):
        pass

    monkeypatch.setattr(runtime, "taichi_errors", (InjectedTaichiError,))

    def fail_after_partial_output(*args):
        args[5][0, 0] = 12345.0
        raise InjectedTaichiError("injected projection failure")

    monkeypatch.setattr(backend._evaluator, "project_polygon_batch", fail_after_partial_output)
    with pytest.warns(RuntimeWarning, match="incomplete batch was discarded"):
        actual, actual_clipped = renderer.project_packets(packets, frame)

    assert actual == expected
    assert actual_clipped == expected_clipped
    assert renderer.last_projection_stats.backend == "python"
    assert renderer.last_projection_stats.fallback_count == len(packets)
    assert "injected projection failure" in renderer.last_projection_stats.diagnostic
    assert not backend.enabled


def test_taichi_sweep_matches_python_for_boundaries_and_dense_candidates(runtime) -> None:
    def entry(index: int, points):
        return ProjectedRenderEntry(
            kind="polygon", stable_index=index, average_depth=100.0,
            points=tuple(points),
        )

    entries = (
        entry(0, ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0))),
        entry(1, ((10.0, 0.0), (20.0, 0.0), (20.0, 10.0), (10.0, 10.0))),
        entry(2, ((0.0, 10.0), (10.0, 10.0), (10.0, 20.0), (0.0, 20.0))),
        entry(3, ((30.0, 30.0), (30.0, 30.0), (30.0, 30.0))),
        entry(4, ((50.0, 0.0), (60.0, 0.0), (60.0, 10.0), (50.0, 10.0))),
    )
    expected, expected_metrics, _ = OverlapDepthSorter().generate_candidates(entries)
    accelerated = OverlapDepthSorter(broad_phase_backend=TaichiBroadPhaseBackend(runtime))
    actual, actual_metrics, _ = accelerated.generate_candidates(entries)

    assert actual == expected
    assert actual_metrics == expected_metrics
    assert accelerated.last_broad_phase_stats.backend == "taichi"
    dense = tuple(
        entry(index, ((0.25, 0.5), (10.25, 0.5), (10.25, 10.5), (0.25, 10.5)))
        for index in range(128)
    )
    expected_dense, _, _ = OverlapDepthSorter().generate_candidates(dense)
    actual_dense, _, _ = accelerated.generate_candidates(dense)
    assert actual_dense == expected_dense
    assert accelerated.last_broad_phase_stats.backend == "taichi"


def test_taichi_sweep_falls_back_only_for_distinct_near_boundaries(runtime) -> None:
    def entry(index: int, min_x: float, max_x: float):
        return ProjectedRenderEntry(
            kind="polygon", stable_index=index, average_depth=100.0,
            points=((min_x, 0.0), (max_x, 0.0), (max_x, 10.0), (min_x, 10.0)),
            projection_accelerated=True,
        )

    sorter = OverlapDepthSorter(broad_phase_backend=TaichiBroadPhaseBackend(runtime))
    exact_ties = (entry(0, 0.0, 10.0), entry(1, 10.0, 20.0), entry(2, 20.0, 30.0))
    expected, _, _ = OverlapDepthSorter().generate_candidates(exact_ties)
    assert sorter.generate_candidates(exact_ties)[0] == expected
    assert sorter.last_broad_phase_stats.backend == "taichi"

    near_ties = (entry(0, 0.0, 10.0), entry(1, 10.0 + 5e-10, 20.0), entry(2, 40.0, 50.0))
    expected, _, _ = OverlapDepthSorter().generate_candidates(near_ties)
    assert sorter.generate_candidates(near_ties)[0] == expected
    assert sorter.last_broad_phase_stats.backend == "python"
    assert "near-boundary" in sorter.last_broad_phase_stats.diagnostic


def test_taichi_sweep_capacity_falls_back_to_complete_python_batch(runtime, monkeypatch) -> None:
    monkeypatch.setattr(taichi_stage_backend, "MAX_BROAD_PHASE_PAIRS", 1)
    entries = tuple(
        ProjectedRenderEntry(
            kind="polygon", stable_index=index, average_depth=100.0,
            points=((0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0)),
        )
        for index in range(3)
    )
    expected, _, _ = OverlapDepthSorter().generate_candidates(entries)
    sorter = OverlapDepthSorter(broad_phase_backend=TaichiBroadPhaseBackend(runtime))
    actual, _, _ = sorter.generate_candidates(entries)

    assert actual == expected
    assert sorter.last_broad_phase_stats.backend == "python"
    assert sorter.last_broad_phase_stats.fallback_count == len(expected)
    assert "capacity exceeded" in sorter.last_broad_phase_stats.diagnostic


def test_broad_phase_kernel_failure_discards_partial_output(runtime, monkeypatch) -> None:
    entries = tuple(
        ProjectedRenderEntry(
            kind="polygon", stable_index=index, average_depth=100.0,
            points=((float(index * 2), 0.0), (float(index * 2 + 10), 0.0),
                    (float(index * 2 + 10), 10.0), (float(index * 2), 10.0)),
        )
        for index in range(4)
    )
    expected, _, _ = OverlapDepthSorter().generate_candidates(entries)
    backend = TaichiBroadPhaseBackend(runtime)
    sorter = OverlapDepthSorter(broad_phase_backend=backend)

    class InjectedTaichiError(Exception):
        pass

    monkeypatch.setattr(runtime, "taichi_errors", (InjectedTaichiError,))

    def fail_after_partial_output(_bounds, _order, _active, pairs, result):
        pairs[0, 0] = 99
        result[0] = 1
        raise InjectedTaichiError("injected broad-phase failure")

    monkeypatch.setattr(backend._evaluator, "sweep_candidate_batch", fail_after_partial_output)
    with pytest.warns(RuntimeWarning, match="incomplete batch was discarded"):
        actual, _, _ = sorter.generate_candidates(entries)

    assert actual == expected
    assert sorter.last_broad_phase_stats.backend == "python"
    assert sorter.last_broad_phase_stats.fallback_count == len(expected)
    assert "injected broad-phase failure" in sorter.last_broad_phase_stats.diagnostic
    assert not backend.enabled


def test_taichi_projection_matches_python_face_edge_segments(runtime) -> None:
    from Animation.draw_in_window_3d_framework import MeshEdgeStyle, Scene3D, TriangleMesh3D

    frame, world = frame_and_world_point()
    mesh = TriangleMesh3D.from_quads(
        (world(100.0, 100.0), world(300.0, 100.0), world(300.0, 260.0), world(100.0, 260.0),
         world(-80.0, 300.0, 20.0), world(500.0, 300.0, 120.0)),
        ((0, 1, 2, 3), (3, 2, 5, 4)),
        SolidMaterial(fill=(120, 130, 140), shaded=False),
        quad_edge_classes=(("grid",) * 4, ("grid",) * 4),
        edge_styles={"grid": MeshEdgeStyle(color=(10, 20, 30))},
        cull_back_faces=False,
    )
    scene = Scene3D()
    scene.add(mesh)
    packets = CpuRenderer3D().collect_packets(scene, frame)
    python_entries, _ = CpuRenderer3D().project_packets(packets, frame)
    taichi_renderer = CpuRenderer3D(projection_backend=TaichiProjectionBackend(runtime))
    taichi_entries, _ = taichi_renderer.project_packets(packets, frame)

    assert taichi_renderer.last_projection_stats.accelerated_count > 0
    assert sum(len(entry.edge_segments) for entry in python_entries) > 0
    assert len(taichi_entries) == len(python_entries)
    for expected, actual in zip(python_entries, taichi_entries):
        assert [segment[:2] for segment in actual.edge_segments] == [segment[:2] for segment in expected.edge_segments]
        for expected_segment, actual_segment in zip(expected.edge_segments, actual.edge_segments):
            for expected_point, actual_point in zip(expected_segment[2:], actual_segment[2:]):
                assert math.isclose(actual_point[0], expected_point[0], rel_tol=1e-10, abs_tol=1e-9)
                assert math.isclose(actual_point[1], expected_point[1], rel_tol=1e-10, abs_tol=1e-9)
