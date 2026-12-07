from __future__ import annotations

import importlib.util
import os
import random
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

import dearcygui as dcg
import pytest

# Not importorskip: importing juliacall starts Julia, and that must wait until the backend has
# chosen the executable and thread count, or juliapkg picks (and may download) its own Julia.
if importlib.util.find_spec("juliacall") is None:
    pytest.skip("juliacall is not installed", allow_module_level=True)

from Animation.draw_in_window_3d_framework import (  # noqa: E402
    Camera3D,
    CpuRenderer3D,
    FrameContext,
    Line3D,
    LineRenderLayer,
    OverlapDepthSorter,
    Polygon3D,
    Scene3D,
    SolidMaterial,
    StageMeasurements,
    Viewport,
)
from Animation.ported_demos.julia_pipeline_backend import (  # noqa: E402
    JuliaRenderPipeline,
    JuliaThreadError,
    JuliaUnavailableError,
    reference_pipeline,
)
from Animation.ported_demos.julia_pipeline_parity import (  # noqa: E402
    build_mixed_scene,
    compare_outputs,
    drawing_signature,
    load_world,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
THREAD_WORLDS = ("throne_room", "organic_frozen_temple", "town", "complex_cave")
MIXED_CAMERAS = tuple(
    (yaw, pitch, zoom, near)
    for yaw in (0.0, 33.0, 90.0, 147.0, 215.0, 300.0)
    for pitch in (12.0, 35.0, 62.0, 85.0)
    for zoom, near in ((1.0, 1.0), (4.0, 1.0), (1.0, 400.0))
)


@pytest.fixture(scope="module")
def backend() -> JuliaRenderPipeline:
    try:
        return JuliaRenderPipeline(threads=1, debug_camera_points=True)
    except JuliaUnavailableError as error:
        pytest.skip(str(error))


@pytest.fixture(scope="module")
def context() -> dcg.Context:
    return dcg.Context()


@pytest.fixture(scope="module")
def mixed_scene(context):
    return build_mixed_scene(context)


def run_both(backend, scene, camera: Camera3D, *, coplanar: bool = False):
    frame = FrameContext(camera, Viewport(900.0, 600.0))
    renderer = CpuRenderer3D(OverlapDepthSorter(use_coplanar_edge_filter=coplanar))
    packets = renderer.collect_packets(scene, frame)
    expected = reference_pipeline(renderer, packets, frame)
    actual = backend.run(renderer, packets, frame)
    assert actual is not None
    return expected, actual


@pytest.mark.parametrize("coplanar", [False, True])
@pytest.mark.parametrize("yaw,pitch,zoom,near", MIXED_CAMERAS[::5])
def test_mixed_scene_matches_python_reference(backend, mixed_scene, coplanar, yaw, pitch, zoom, near) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), yaw, pitch, zoom, near_plane=near)
    expected, actual = run_both(backend, mixed_scene, camera, coplanar=coplanar)

    assert compare_outputs(expected, actual) == []
    assert actual.sort_stats.exact_backend == "julia"


def test_cycle_fallback_ordering_matches_python(backend, mixed_scene) -> None:
    cycles = 0
    for yaw, pitch, zoom, near in MIXED_CAMERAS:
        expected, actual = run_both(backend, mixed_scene, Camera3D((0.0, 0.0, 20.0), yaw, pitch, zoom, near_plane=near))
        assert compare_outputs(expected, actual) == []
        cycles += expected.cycle_detected
    assert cycles > 0


@pytest.mark.parametrize("world", ["throne_room", "town", "hillside_town", "organic_frozen_temple", "complex_cave"])
@pytest.mark.parametrize("yaw,pitch,zoom", [(0.0, 52.0, 3.5), (180.0, 70.0, 0.25)])
def test_ported_worlds_match_python_reference(backend, context, world, yaw, pitch, zoom) -> None:
    scene, avatar = load_world(world, context)
    expected, actual = run_both(backend, scene, Camera3D(avatar.center, yaw, pitch, zoom))

    assert compare_outputs(expected, actual) == []
    assert len(actual.prepared) > 0


def test_styled_edge_worlds_report_owned_segments(backend, context) -> None:
    scene, avatar = load_world("town", context)
    expected, actual = run_both(backend, scene, Camera3D(avatar.center, 37.0, 35.0, 1.0))

    assert actual.styled_edge_segments > 0
    assert actual.styled_edge_segments == expected.styled_edge_segments
    assert actual.styled_edge_lines == expected.styled_edge_lines


def test_static_cache_matches_uncached_pipeline_during_motion(context) -> None:
    try:
        backend = JuliaRenderPipeline(threads=1, cache_static=True)
    except JuliaUnavailableError as error:
        pytest.fail(f"Julia is required for cache parity: {error}")
    scene = build_mixed_scene(context)
    renderer = CpuRenderer3D(OverlapDepthSorter(), pipeline_backend=backend)
    box = next(item for item in scene.iter_visible() if type(item).__name__ == "Box3D")
    for step, (yaw, near) in enumerate(((33.0, 1.0), (33.0, 1.0), (80.0, 1.0), (80.0, 1.0), (147.0, 400.0))):
        if step >= 2:
            box.center = (box.center[0] + 1.0, *box.center[1:])
        frame = FrameContext(Camera3D((0.0, 0.0, 20.0), yaw, 35.0, 1.0, near_plane=near), Viewport(900.0, 600.0))
        packets = renderer.collect_packets(scene, frame)
        reference_renderer = CpuRenderer3D(OverlapDepthSorter())
        expected = reference_pipeline(reference_renderer, reference_renderer.collect_packets(scene, frame), frame)
        actual = backend.run(renderer, packets, frame)
        assert actual is not None
        assert compare_outputs(expected, actual, check_camera_points=False) == []


def test_static_cache_matches_styled_edge_world_during_motion(context) -> None:
    try:
        backend = JuliaRenderPipeline(threads=1, cache_static=True)
    except JuliaUnavailableError as error:
        pytest.fail(f"Julia is required for cache parity: {error}")
    scene, avatar = load_world("town", context)
    renderer = CpuRenderer3D(OverlapDepthSorter(), pipeline_backend=backend)
    reference_renderer = CpuRenderer3D(OverlapDepthSorter())
    for yaw in (37.0, 42.0, 47.0):
        avatar.center = (avatar.center[0] + 1.0, *avatar.center[1:])
        frame = FrameContext(Camera3D(avatar.center, yaw, 35.0, 1.0), Viewport(900.0, 600.0))
        expected = reference_pipeline(reference_renderer, reference_renderer.collect_packets(scene, frame), frame)
        actual = backend.run(renderer, renderer.collect_packets(scene, frame), frame)
        assert actual is not None
        assert compare_outputs(expected, actual, check_camera_points=False) == []
        assert actual.styled_edge_segments == expected.styled_edge_segments

def build_fuzz_scene(seed: int, count: int = 240) -> Scene3D:
    """Seeded polygons and lines that stress clipping, touching/coplanar overlaps and degenerate geometry."""
    rng = random.Random(seed)
    scene = Scene3D()
    materials = (
        SolidMaterial(fill=(120, 90, 60), outline=None, thickness=-1.0, shaded=False),
        SolidMaterial(fill=(60, 120, 90), outline=(0, 0, 0), thickness=1.0, line_occluder=False),
        SolidMaterial(fill=(60, 60, 200, 100), outline=None, thickness=-1.0, line_occluder=False),
        SolidMaterial(fill=(200, 200, 90), outline=None, thickness=-1.0),
    )

    def point(spread: float = 160.0, height: float = 120.0) -> tuple[float, float, float]:
        return (rng.uniform(-spread, spread), rng.uniform(-spread, spread), rng.uniform(-10.0, height))

    for _ in range(count):
        roll = rng.random()
        if roll < 0.40:
            x, y = rng.randrange(-8, 8) * 20.0, rng.randrange(-8, 8) * 20.0
            z, size = rng.choice((0.0, 0.0, 10.0, 40.0)), rng.choice((20.0, 40.0))
            points = ((x, y, z), (x + size, y, z), (x + size, y + size, z), (x, y + size, z))
        elif roll < 0.60:
            x, y, z = rng.randrange(-8, 8) * 20.0, rng.randrange(-8, 8) * 20.0, rng.choice((0.0, 20.0))
            size, rise = rng.choice((20.0, 40.0)), rng.choice((20.0, 60.0))
            points = ((x, y, z), (x + size, y, z), (x + size, y, z + rise), (x, y, z + rise))
        elif roll < 0.72:
            a, b = point(), point()
            points = rng.choice((
                (a, b, tuple(a[i] + 2.0 * (b[i] - a[i]) for i in range(3))),
                (a, a, b, b),
                (a, b, (a[0] + 1e-7, a[1], a[2])),
            ))
        elif roll < 0.84:
            points = tuple(point(spread=900.0, height=400.0) for _ in range(rng.choice((3, 4, 5))))
        else:
            points = tuple(point() for _ in range(rng.choice((3, 4, 6))))
        scene.add(Polygon3D(points=points, material=rng.choice(materials), cull_back_face=rng.random() < 0.4))
    for _ in range(60):
        scene.add(Line3D(
            start=point(spread=260.0), end=point(spread=260.0), color=(255, 255, 255), thickness=1.0,
            render_layer=rng.choice((LineRenderLayer.WORLD, LineRenderLayer.WORLD, LineRenderLayer.UTILITY)),
        ))
    return scene


FUZZ_CAMERAS = ((0.0, 52.0, 1.0, 1.0), (33.0, 20.0, 2.0, 1.0), (180.0, 85.0, 0.5, 1.0), (270.0, 8.0, 1.0, 150.0))


@pytest.mark.parametrize("coplanar", [False, True])
@pytest.mark.parametrize("seed", range(6))
def test_fuzzed_degenerate_and_boundary_polygons_match_python(backend, seed, coplanar) -> None:
    scene = build_fuzz_scene(seed)
    for yaw, pitch, zoom, near in FUZZ_CAMERAS:
        expected, actual = run_both(backend, scene, Camera3D((0.0, 0.0, 20.0), yaw, pitch, zoom, near_plane=near),
                                    coplanar=coplanar)
        assert compare_outputs(expected, actual) == [], (seed, yaw, pitch, zoom, near)


def test_comparison_detects_a_tampered_result(backend, mixed_scene) -> None:
    expected, actual = run_both(backend, mixed_scene, Camera3D((0.0, 0.0, 20.0), 33.0, 35.0, 1.0))
    assert compare_outputs(expected, actual) == []

    first = actual.prepared[0]
    moved = replace(first.entry, average_depth=first.entry.average_depth + 1e-9)
    tampered = replace(actual, prepared=(replace(first, entry=moved), *actual.prepared[1:]))
    assert any("average_depth" in problem for problem in compare_outputs(expected, tampered))
    assert any("clipped_count" in problem for problem in compare_outputs(expected, replace(actual, clipped_count=actual.clipped_count + 1)))
    assert compare_outputs(expected, replace(actual, prepared=actual.prepared[:-1])) != []


def test_empty_scene_and_unsupported_sorter(backend, context) -> None:
    camera = Camera3D((0.0, 0.0, 0.0), 0.0, 35.0, 1.0)
    frame = FrameContext(camera, Viewport(900.0, 600.0))
    renderer = CpuRenderer3D()
    empty = backend.run(renderer, renderer.collect_packets(Scene3D(), frame), frame)
    assert empty is not None and empty.prepared == () and empty.clipped_count == 0

    renderer.sorter.exact_test_backend = object()  # type: ignore[assignment]
    assert backend.run(renderer, (), frame) is None


def test_render_through_renderer_draws_the_same_nodes(backend, context, mixed_scene) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), 147.0, 35.0, 1.0)

    def draw(renderer, measurements=None):
        drawing = dcg.DrawingList(context)
        stats = renderer.render(context, drawing, mixed_scene, camera, Viewport(900.0, 600.0), measurements=measurements)
        return stats, drawing_signature(drawing)

    plain_stats, plain_tree = draw(CpuRenderer3D())
    measurements = StageMeasurements()
    piped_stats, piped_tree = draw(CpuRenderer3D(pipeline_backend=backend), measurements)

    assert piped_tree == plain_tree
    assert piped_stats.emitted_count == plain_stats.emitted_count
    assert piped_stats.projection_stats.backend == "julia"
    assert piped_stats.projection_stats.kernel_ns > 0
    assert measurements.durations_ns["exact_tests"] > 0


def test_calling_from_another_thread_is_refused_instead_of_hanging(backend, mixed_scene) -> None:
    camera = Camera3D((0.0, 0.0, 20.0), 33.0, 35.0, 1.0)
    frame = FrameContext(camera, Viewport(900.0, 600.0))
    renderer = CpuRenderer3D(OverlapDepthSorter())
    packets = renderer.collect_packets(mixed_scene, frame)
    outcome: list[BaseException] = []

    def call_from_worker() -> None:
        try:
            backend.run(renderer, packets, frame)
        except BaseException as error:  # noqa: BLE001 - the test inspects whatever the call raised
            outcome.append(error)

    worker = threading.Thread(target=call_from_worker, daemon=True)
    worker.start()
    worker.join(timeout=30)

    assert not worker.is_alive(), "the Julia call hung instead of being refused"
    assert len(outcome) == 1 and isinstance(outcome[0], JuliaThreadError)
    assert backend.run(renderer, packets, frame) is not None


def test_thread_counts_produce_identical_output() -> None:
    # The pytest process has already fixed its own Julia thread count, so each run gets a clean environment.
    environment = {
        key: value for key, value in os.environ.items()
        if key not in ("PYTHON_JULIACALL_THREADS", "PYTHON_JULIACALL_HANDLE_SIGNALS")
    }

    def digests(threads: int) -> dict[str, str]:
        completed = subprocess.run(
            [sys.executable, "-m", "Animation.ported_demos.julia_pipeline_parity",
             "--worlds", ",".join(THREAD_WORLDS), "--threads", str(threads)],
            cwd=REPO_ROOT, env=environment, capture_output=True, text=True, timeout=900, check=False,
        )
        assert completed.returncode == 0, completed.stderr[-2000:]
        values = {parts[1]: parts[2] for parts in (line.split() for line in completed.stdout.splitlines())
                  if parts and parts[0] == "digest"}
        count = next(line for line in completed.stdout.splitlines() if line.startswith("julia_threads"))
        assert count == f"julia_threads {threads}"
        return values

    single, multi = digests(1), digests(4)
    assert set(single) == set(THREAD_WORLDS)
    assert single == multi
