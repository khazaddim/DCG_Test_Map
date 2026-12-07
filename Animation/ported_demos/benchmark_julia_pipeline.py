"""Benchmark the Julia render pipeline against the Python path on the shared fixed headless workloads.

Julia fixes its thread count per process, so one invocation measures the Python baseline and one Julia
thread count. Run it once per thread count, then combine reports with `merge_pipeline_reports.py`.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import dearcygui as dcg

from Animation.draw_in_window_3d_framework import CpuRenderer3D, FrameContext, OverlapDepthSorter
from Animation.draw_in_window_3d_framework.profiling import STAGES, StageMeasurements
from Animation.draw_in_window_3d_framework.widget import FramePublisher
from Animation.ported_demos.benchmark_taichi_stages import (
    WORLD_CASES,
    Workload,
    build_workloads,
    build_world_workloads,
)
from Animation.ported_demos.julia_pipeline_backend import (
    JuliaRenderPipeline,
    JuliaUnavailableError,
    reference_pipeline,
)
from Animation.ported_demos.julia_pipeline_parity import compare_outputs

DEFAULT_CASES = ("temple-default", "temple-wide", "sparse-100", "dense-128", "clipping-16")


def _run_workload(
    workload: Workload, backend: JuliaRenderPipeline | None, samples: int, warmups: int, motion: bool,
) -> dict:
    renderer = CpuRenderer3D(OverlapDepthSorter(), pipeline_backend=backend)
    if motion and workload.avatar is None:
        raise ValueError(f"{workload.name}: motion requires a workload with an avatar")
    original_center = workload.avatar.center if workload.avatar is not None else None

    def camera_for(step: int):
        if not motion:
            return workload.camera
        assert workload.avatar is not None and original_center is not None
        workload.avatar.center = (original_center[0] + step, original_center[1], original_center[2])
        return replace(workload.camera, yaw_deg=workload.camera.yaw_deg + step * 2.0)

    def verify(camera):
        current_frame = FrameContext(camera, workload.viewport)
        current_packets = renderer.collect_packets(workload.scene, current_frame)
        reference_renderer = CpuRenderer3D(OverlapDepthSorter())
        reference_packets = reference_renderer.collect_packets(workload.scene, current_frame)
        expected = reference_pipeline(reference_renderer, reference_packets, current_frame)
        assert backend is not None
        actual = backend.run(renderer, current_packets, current_frame)
        if actual is None:
            raise RuntimeError(f"{workload.name}: the Julia backend declined the frame")
        problems = compare_outputs(expected, actual, check_camera_points=False)
        if problems:
            raise RuntimeError(f"{workload.name}: Julia output differs from Python: {problems[:3]}")

    frame = FrameContext(workload.camera, workload.viewport)
    packets = renderer.collect_packets(workload.scene, frame)
    parity = "reference"
    if backend is not None:
        reference_renderer = CpuRenderer3D(OverlapDepthSorter())
        reference_packets = reference_renderer.collect_packets(workload.scene, frame)
        expected = reference_pipeline(reference_renderer, reference_packets, frame)
        actual = backend.run(renderer, packets, frame)
        if actual is None:
            raise RuntimeError(f"{workload.name}: the Julia backend declined the frame")
        problems = compare_outputs(expected, actual, check_camera_points=False)
        if problems:
            raise RuntimeError(f"{workload.name}: Julia output differs from Python: {problems[:3]}")
        parity = "passed"

    context = dcg.Context()
    parent = dcg.DrawingList(context)
    publisher = FramePublisher(context, parent)
    try:
        renderer.render(context, publisher.back_layer, workload.scene, workload.camera, workload.viewport)
        publisher.publish_back_layer()
        for step in range(warmups):
            camera = camera_for(step)
            timing = StageMeasurements()
            timing.measure("back_layer_cleanup", publisher.prepare_back_layer)
            renderer.render(
                context, publisher.back_layer, workload.scene, camera, workload.viewport,
                measurements=timing,
            )
            timing.measure("publication_cleanup", publisher.publish_back_layer)
            timing.finish()

        raw_samples = []
        bridge_samples = []
        last_stats = None
        for sample in range(samples):
            camera = camera_for(warmups + sample)
            if motion and backend is not None:
                verify(camera)
            timing = StageMeasurements()
            timing.measure("back_layer_cleanup", publisher.prepare_back_layer)
            last_stats = renderer.render(
                context, publisher.back_layer, workload.scene, camera, workload.viewport,
                measurements=timing,
            )
            timing.measure("publication_cleanup", publisher.publish_back_layer)
            raw_samples.append(timing.finish())
            projection = last_stats.projection_stats
            bridge_samples.append((projection.packing_ns, projection.kernel_ns, projection.reconstruction_ns))
        assert last_stats is not None
        if renderer.pipeline_fallback_reason:
            raise RuntimeError(f"{workload.name}: Julia pipeline fell back: {renderer.pipeline_fallback_reason}")
    finally:
        parent.delete_item()
        if workload.avatar is not None and original_center is not None:
            workload.avatar.center = original_center

    durations = {
        stage: [sample[stage] for sample in raw_samples]
        for stage in (*STAGES, "total_rebuild", "unaccounted")
    }
    sort_stats = last_stats.sort_stats
    result = {
        "packet_count": last_stats.packet_count,
        "projected_count": last_stats.projected_count,
        "candidate_pairs": sort_stats.bounds_candidate_pair_count if sort_stats else 0,
        "accepted_edges": sort_stats.accepted_edge_count if sort_stats else 0,
        "cycle_detected": last_stats.cycle_detected,
        "parity": parity,
        "motion": motion,
        "raw_samples_ns": raw_samples,
        "median_stage_ms": {stage: median(values) / 1e6 for stage, values in durations.items()},
        "projection": asdict(last_stats.projection_stats),
        "broad_phase": asdict(sort_stats) if sort_stats is not None else None,
    }
    if backend is not None:
        result["julia_bridge_median_ms"] = {
            name: median(sample[index] for sample in bridge_samples) / 1e6
            for index, name in enumerate(("pack", "julia_pipeline", "unpack"))
        }
    return result


def _run_mode(
    mode: str, workloads: tuple[Workload, ...], samples: int, warmups: int, threads: int,
    cache_static: bool, motion: bool,
) -> dict:
    backend = JuliaRenderPipeline(threads=threads, cache_static=cache_static) if mode != "python" else None
    result = {
        "threads": threads if backend is not None else None,
        "selected_stages": [] if backend is None else ["projection", "broad_phase", "exact_tests", "ordering", "line_occlusion"],
        "runtime_initialization_ns": 0 if backend is None else backend.initialization_ns,
        "julia_version": None if backend is None else backend.julia_version,
        "julia_thread_count": None if backend is None else backend.thread_count,
        "workloads": {},
    }
    for workload in workloads:
        result["workloads"][workload.name] = _run_workload(workload, backend, samples, warmups, motion)
        if backend is not None:
            result["first_use_ns"] = backend.first_use_ns
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--julia-threads", type=int, default=1)
    parser.add_argument("--julia-static-cache", action="store_true", help="enable experimental static input caching")
    parser.add_argument("--motion", action="store_true", help="move the avatar and rotate the camera between rebuilds")
    parser.add_argument("--case", action="append", choices=(*DEFAULT_CASES, *WORLD_CASES))
    parser.add_argument("--mode", action="append", choices=("python", "julia"),
                        help="python baseline and/or the Julia pipeline (default: both)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.samples < 1 or args.warmups < 0 or args.julia_threads < 1:
        parser.error("require positive samples and threads, and nonnegative warmups")
    if args.output.exists():
        parser.error(f"output already exists: {args.output}")

    cases = args.case or list(DEFAULT_CASES)
    selected = tuple(workload for workload in build_workloads() if workload.name in cases)
    if any(case in WORLD_CASES for case in cases):
        selected += build_world_workloads(cases)
    if args.motion and any(workload.avatar is None for workload in selected):
        parser.error("--motion requires workloads with an avatar")
    modes = args.mode or ["python", "julia"]
    if args.julia_static_cache and "julia" not in modes:
        parser.error("--julia-static-cache requires the julia mode")

    results = {}
    for mode in modes:
        name = "python" if mode == "python" else f"julia-{args.julia_threads}t"
        print(f"Running {name}", flush=True)
        try:
            results[name] = _run_mode(
                mode, selected, args.samples, args.warmups, args.julia_threads,
                args.julia_static_cache, args.motion,
            )
        except JuliaUnavailableError as error:
            parser.error(str(error))
        for workload_name, result in results[name]["workloads"].items():
            print(
                f"  {workload_name}: {result['median_stage_ms']['total_rebuild']:.3f} ms total, "
                f"parity {result['parity']}", flush=True,
            )

    import numpy

    versions = {"numpy": numpy.__version__, "dearcygui": getattr(dcg, "__version__", "unknown")}
    if "julia" in modes:
        import juliacall

        versions["juliacall"] = getattr(juliacall, "__version__", "unknown")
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
        "package_versions": versions,
        "samples": args.samples,
        "warmups": args.warmups,
        "julia_static_cache": args.julia_static_cache,
        "motion": args.motion,
        "scope": "headless complete retained renderer rebuild through publication and cleanup",
        "mode_order": list(results),
        "modes": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
    print(f"Report: {args.output}", flush=True)


if __name__ == "__main__":
    main()
