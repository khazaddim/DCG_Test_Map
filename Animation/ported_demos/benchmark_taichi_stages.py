"""Compare optional Taichi renderer stages on fixed headless scene workloads."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter_ns
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import dearcygui as dcg

from Animation.draw_in_window_3d_framework import (
    Box3D,
    Camera3D,
    CpuRenderer3D,
    FrameContext,
    OverlapDepthSorter,
    Polygon3D,
    Scene3D,
    SolidMaterial,
    Viewport,
)
from Animation.draw_in_window_3d_framework.profiling import STAGES, StageMeasurements
from Animation.draw_in_window_3d_framework.widget import FramePublisher
from Animation.ported_demos.benchmark_pipeline import build_fixture


@dataclass(frozen=True)
class Workload:
    name: str
    scene: Scene3D
    camera: Camera3D
    viewport: Viewport
    avatar: Box3D | None = None


@dataclass(frozen=True)
class Mode:
    name: str
    projection: bool = False
    broad_phase: bool = False
    exact: bool = False
    threads: int = 0


def build_workloads() -> tuple[Workload, ...]:
    workloads = []
    for zoom, name in ((3.5, "temple-default"), (0.25, "temple-wide")):
        from Animation.ported_demos import organic_frozen_temple_hot_reload_world as temple

        scene, avatar = temple.build_scene()
        workloads.append(Workload(
            name, scene,
            Camera3D(avatar.center, 0.0, 52.0, zoom),
            Viewport(900.0, 600.0),
            avatar,
        ))

    sparse = build_fixture(100, include_lines=False)
    workloads.append(Workload(
        "sparse-100", sparse.scene, sparse.frame.camera, sparse.frame.viewport,
    ))

    dense_view = Viewport(1024.0, 768.0)
    dense_camera = Camera3D((0.0, 0.0, 0.0), 0.0, 0.0, 1.0, near_plane=1.0)
    dense_frame = FrameContext(dense_camera, dense_view)
    distance = dense_camera.distance(dense_view)
    focal = dense_camera.focal_length(dense_view)
    dense_scene = Scene3D()
    material = SolidMaterial(fill=(130, 160, 190), shaded=False)
    for index in range(128):
        depth = 80.0 + index * 0.25
        screen_points = ((420.25, 300.5), (600.75, 300.5), (600.75, 480.25), (420.25, 480.25))
        camera_points = tuple(
            ((x - dense_view.width * 0.5) * depth / focal,
             (y - dense_view.height * 0.5) * depth / focal,
             depth)
            for x, y in screen_points
        )
        world_points = tuple((x, y, distance - z) for x, y, z in camera_points)
        dense_scene.add(Polygon3D(world_points, material, cull_back_face=False))
    workloads.append(Workload("dense-128", dense_scene, dense_camera, dense_view))

    clip_view = Viewport(800.0, 600.0)
    clip_camera = Camera3D((0.0, 0.0, 0.0), 0.0, 0.0, 1.0, near_plane=25.0)
    clip_distance = clip_camera.distance(clip_view)
    clip_focal = clip_camera.focal_length(clip_view)

    def world_point(screen_x: float, screen_y: float, depth: float):
        return (
            (screen_x - clip_view.width * 0.5) * depth / clip_focal,
            (screen_y - clip_view.height * 0.5) * depth / clip_focal,
            clip_distance - depth,
        )

    clip_scene = Scene3D()
    for index in range(16):
        left = -30.0 + index * 43.0
        depth = 20.0 if index % 2 == 0 else 90.0
        polygon_depths = (depth, 90.0, 90.0, depth)
        screen = ((left, 90.0), (left + 75.0, 90.0),
                  (left + 75.0, 155.0), (left, 155.0))
        clip_scene.add(Polygon3D(
            tuple(world_point(x, y, z) for (x, y), z in zip(screen, polygon_depths)),
            material, cull_back_face=False,
        ))
    workloads.append(Workload("clipping-16", clip_scene, clip_camera, clip_view))
    return tuple(workloads)


WORLD_CASES = (
    "throne-room", "town", "hillside-town", "cave", "complex-cave", "trippy-cave",
    "volcano-cave", "frozen-temple", "organic-frozen-temple", "wizard-room",
)
_WORLD_TEXTURE_CONTEXTS: list = []


def build_world_workloads(names: Sequence[str] | None = None) -> tuple[Workload, ...]:
    """Fixed views of ported worlds; opt-in through `--case` so default runs are unchanged."""
    from Animation.ported_demos.julia_pipeline_parity import load_world

    context = dcg.Context()
    _WORLD_TEXTURE_CONTEXTS.append(context)  # world textures must outlive the workloads
    workloads = []
    for name in WORLD_CASES:
        if names is not None and name not in names:
            continue
        world_name = "open_room" if name == "wizard-room" else name.replace("-", "_")
        scene, avatar = load_world(world_name, context)
        workloads.append(Workload(
            name, scene, Camera3D(avatar.center, 37.0, 35.0, 1.0), Viewport(900.0, 600.0),
            avatar,
        ))
    return tuple(workloads)


def build_modes() -> tuple[Mode, ...]:
    modes = [Mode("python")]
    for threads in (1, 8):
        suffix = f"cpu-{threads}t"
        modes.extend((
            Mode(f"exact-{suffix}", exact=True, threads=threads),
            Mode(f"projection-{suffix}", projection=True, threads=threads),
            Mode(f"broad-phase-{suffix}", broad_phase=True, threads=threads),
            Mode(f"projection-broad-phase-{suffix}", projection=True, broad_phase=True, threads=threads),
            Mode(f"projection-exact-{suffix}", projection=True, exact=True, threads=threads),
            Mode(f"broad-phase-exact-{suffix}", broad_phase=True, exact=True, threads=threads),
            Mode(f"all-stages-{suffix}", projection=True, broad_phase=True, exact=True, threads=threads),
        ))
    return tuple(modes)


def _reference(workload: Workload):
    frame = FrameContext(workload.camera, workload.viewport)
    renderer = CpuRenderer3D()
    sorter = OverlapDepthSorter()
    packets = renderer.collect_packets(workload.scene, frame)
    entries, _ = renderer.project_packets(packets, frame)
    pairs, _, _ = sorter.generate_candidates(entries)
    edges = sorter.test_overlaps(entries, pairs, frame)
    ordered, accepted_edges = sorter.order_entries(entries, edges)
    return frame, packets, entries, pairs, edges, ordered, accepted_edges


def _assert_close_entries(expected, actual, workload_name: str) -> None:
    if len(expected) != len(actual):
        raise RuntimeError(f"{workload_name}: projected entry count differs")
    for first, second in zip(expected, actual):
        if first.stable_index != second.stable_index or first.kind != second.kind:
            raise RuntimeError(f"{workload_name}: projected packet order differs")
        if len(first.points) != len(second.points):
            raise RuntimeError(f"{workload_name}: projected polygon topology differs")
        for expected_point, actual_point in zip(first.points, second.points):
            if not all(
                math.isclose(value, expected_value, rel_tol=1e-10, abs_tol=1e-9)
                for value, expected_value in zip(actual_point, expected_point)
            ):
                raise RuntimeError(f"{workload_name}: projected point differs")


def _run_mode(mode: Mode, workloads: tuple[Workload, ...], samples: int, warmups: int) -> dict:
    runtime = None
    exact_backend = None
    projection_backend = None
    broad_phase_backend = None
    if mode.threads:
        from Animation.ported_demos.taichi_exact_backend import TaichiRuntime, TaichiExactBackend

        runtime = TaichiRuntime(cpu_threads=mode.threads, label=f"Taichi {mode.name}")
        if not runtime.enabled:
            raise RuntimeError(runtime.diagnostic)
        if mode.exact:
            exact_backend = TaichiExactBackend(runtime=runtime)
        if mode.projection or mode.broad_phase:
            from Animation.ported_demos.taichi_stage_backend import (
                TaichiBroadPhaseBackend,
                TaichiProjectionBackend,
            )

            if mode.projection:
                projection_backend = TaichiProjectionBackend(runtime)
            if mode.broad_phase:
                broad_phase_backend = TaichiBroadPhaseBackend(runtime)

    taichi_version = None
    if runtime is not None:
        version = runtime.evaluator.ti.__version__
        taichi_version = (
            ".".join(map(str, version))
            if isinstance(version, (tuple, list))
            else str(version)
        )

    mode_result = {
        "threads": mode.threads or None,
        "selected_stages": [
            stage for enabled, stage in (
                (mode.projection, "projection"),
                (mode.broad_phase, "broad_phase"),
                (mode.exact, "exact_tests"),
            ) if enabled
        ],
        "runtime_initialization_ns": 0 if runtime is None else runtime.initialization_ns,
        "taichi_version": taichi_version,
        "workloads": {},
    }
    try:
        for workload in workloads:
            frame = FrameContext(workload.camera, workload.viewport)
            renderer = CpuRenderer3D(
                OverlapDepthSorter(
                    exact_test_backend=exact_backend,
                    broad_phase_backend=broad_phase_backend,
                ),
                projection_backend=projection_backend,
            )
            sorter = renderer.sorter
            ref_frame, ref_packets, ref_entries, ref_pairs, ref_edges, ref_order, ref_accepted = _reference(workload)
            packets = renderer.collect_packets(workload.scene, frame)
            entries, _ = renderer.project_packets(packets, frame)
            pairs, _, _ = sorter.generate_candidates(entries)
            edges = sorter.test_overlaps(entries, pairs, frame)
            ordered, accepted = sorter.order_entries(entries, edges)
            _assert_close_entries(ref_entries, entries, workload.name)
            if pairs != ref_pairs:
                raise RuntimeError(f"{mode.name}/{workload.name}: ordered candidate pairs differ")
            if edges != ref_edges:
                raise RuntimeError(f"{mode.name}/{workload.name}: directed exact edges differ")
            if (
                tuple(entry.stable_index for entry in ordered.entries)
                != tuple(entry.stable_index for entry in ref_order.entries)
                or ordered.cycle_detected != ref_order.cycle_detected
                or accepted != ref_accepted
            ):
                raise RuntimeError(f"{mode.name}/{workload.name}: stable draw order or cycle state differs")

            context = dcg.Context()
            parent = dcg.DrawingList(context)
            publisher = FramePublisher(context, parent)
            renderer.render(context, publisher.back_layer, workload.scene, workload.camera, workload.viewport)
            publisher.publish_back_layer()
            for _ in range(warmups):
                timing = StageMeasurements()
                timing.measure("back_layer_cleanup", publisher.prepare_back_layer)
                renderer.render(
                    context, publisher.back_layer, workload.scene,
                    workload.camera, workload.viewport, measurements=timing,
                )
                timing.measure("publication_cleanup", publisher.publish_back_layer)
                timing.finish()

            raw_samples = []
            last_stats = None
            for _ in range(samples):
                timing = StageMeasurements()
                timing.measure("back_layer_cleanup", publisher.prepare_back_layer)
                last_stats = renderer.render(
                    context, publisher.back_layer, workload.scene,
                    workload.camera, workload.viewport, measurements=timing,
                )
                timing.measure("publication_cleanup", publisher.publish_back_layer)
                raw_samples.append(timing.finish())
            assert last_stats is not None
            durations = {
                stage: [sample[stage] for sample in raw_samples]
                for stage in (*STAGES, "total_rebuild", "unaccounted")
            }
            mode_result["workloads"][workload.name] = {
                "packet_count": len(ref_packets),
                "projected_count": len(ref_entries),
                "candidate_pairs": len(ref_pairs),
                "accepted_edges": ref_accepted,
                "cycle_detected": ref_order.cycle_detected,
                "parity": "passed",
                "raw_samples_ns": raw_samples,
                "median_stage_ms": {
                    stage: median(values) / 1e6 for stage, values in durations.items()
                },
                "projection": asdict(last_stats.projection_stats),
                "broad_phase": (
                    asdict(last_stats.sort_stats)
                    if last_stats.sort_stats is not None else None
                ),
            }
            parent.delete_item()
        return mode_result
    finally:
        if runtime is not None:
            runtime.evaluator.ti.reset()


def main() -> None:
    modes = build_modes()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--case", action="append", choices=(
        "temple-default", "temple-wide", "sparse-100", "dense-128", "clipping-16", *WORLD_CASES,
    ))
    parser.add_argument("--mode", action="append", choices=tuple(mode.name for mode in modes))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.samples < 1 or args.warmups < 0:
        parser.error("require positive samples and nonnegative warmups")
    if args.output.exists():
        parser.error(f"output already exists: {args.output}")
    selected_workloads = tuple(
        workload for workload in build_workloads()
        if args.case is None or workload.name in args.case
    )
    if args.case is not None and any(case in WORLD_CASES for case in args.case):
        selected_workloads += build_world_workloads(args.case)
    selected_modes = tuple(
        mode for mode in modes
        if args.mode is None or mode.name in args.mode
    )
    results = {}
    for mode in selected_modes:
        print(f"Running {mode.name}", flush=True)
        results[mode.name] = _run_mode(mode, selected_workloads, args.samples, args.warmups)
        for name, result in results[mode.name]["workloads"].items():
            print(
                f"  {name}: {result['median_stage_ms']['total_rebuild']:.3f} ms total, "
                f"{result['candidate_pairs']:,} candidates, parity passed",
                flush=True,
            )
    report = {
        "schema_version": 1,
        "command": [sys.executable, *sys.argv],
        "repository_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True,
        ).strip(),
        "worktree_dirty": bool(subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True,
        ).strip()),
        "timing_unit": "nanoseconds",
        "python_version": platform.python_version(),
        "executable": sys.executable,
        "platform": platform.platform(),
        "logical_cpus": os.cpu_count(),
        "samples": args.samples,
        "warmups": args.warmups,
        "scope": "headless complete retained renderer rebuild through publication and cleanup",
        "mode_order": [mode.name for mode in selected_modes],
        "modes": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
    print(f"Report: {args.output}", flush=True)


if __name__ == "__main__":
    main()
