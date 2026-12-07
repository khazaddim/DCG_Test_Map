"""Town host with optional CPU rebuild telemetry and detailed captures."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import traceback
from types import ModuleType
from typing import TYPE_CHECKING, Sequence

import dearcygui as dcg

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from Animation.draw_in_window_3d_framework.profiling import RenderTelemetry
from Animation.draw_in_window_3d_framework.profiling_panel import ProfilingPanel
from Animation.draw_in_window_3d_framework.scene import BroadPhaseBackend, ExactTestBackend
from Animation.draw_in_window_3d_framework.renderer import PipelineBackend, ProjectionBackend
from Animation.ported_demos import town_hot_reload as host

if TYPE_CHECKING:
    from Animation.ported_demos.julia_pipeline_backend import JuliaRenderPipeline

USE_SWEEP_AND_PRUNE = host.USE_SWEEP_AND_PRUNE


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Launch an interactive world with CPU rebuild profiling.")
    backend_options = parser.add_mutually_exclusive_group()
    backend_options.add_argument(
        "--taichi-exact-tests",
        action="store_true",
        help="opt in to Taichi CPU exact overlap tests; defaults to Python",
    )
    backend_options.add_argument(
        "--taichi-vulkan-float32",
        action="store_true",
        help="experimental Vulkan GPU exact tests; float32 can produce incorrect ordering",
    )
    parser.add_argument(
        "--taichi-projection",
        action="store_true",
        help="opt in to Taichi CPU projection/clipping for supported solid polygons",
    )
    parser.add_argument(
        "--taichi-broad-phase",
        action="store_true",
        help="opt in to Taichi CPU sweep-and-prune candidate generation",
    )
    parser.add_argument(
        "--taichi-cpu-threads",
        type=int,
        help="maximum Taichi CPU threads (requires a Taichi CPU stage; default: 1)",
    )
    parser.add_argument(
        "--julia-pipeline",
        action="store_true",
        help="opt in to the experimental Julia pipeline (projection, ordering, line occlusion); "
             "needs Julia and the .venv-julia environment, not .venv-taichi",
    )
    parser.add_argument(
        "--julia-threads",
        type=int,
        help="Julia threads (requires --julia-pipeline; default: 1)",
    )
    parser.add_argument(
        "--julia-static-cache",
        action="store_true",
        help="experimentally reuse unchanged Julia scene inputs (requires --julia-pipeline)",
    )
    parser.add_argument(
        "--no-reuse-camera-transforms",
        action="store_true",
        help="use repeated world-to-camera transforms for projection comparison",
    )
    parser.add_argument(
        "--legacy-mesh-edges",
        action="store_true",
        help="draw styled/face-attached mesh edges as standalone occluded world lines, for comparison",
    )
    args = parser.parse_args(argv)
    cpu_stage_selected = (
        args.taichi_exact_tests or args.taichi_projection or args.taichi_broad_phase
    )
    if args.taichi_vulkan_float32 and (args.taichi_projection or args.taichi_broad_phase):
        parser.error("--taichi-vulkan-float32 cannot be combined with Taichi CPU projection or broad phase")
    if args.taichi_cpu_threads is not None:
        if not cpu_stage_selected:
            parser.error("--taichi-cpu-threads requires at least one Taichi CPU stage")
        if args.taichi_vulkan_float32:
            parser.error("--taichi-cpu-threads cannot be combined with --taichi-vulkan-float32")
        if args.taichi_cpu_threads < 1:
            parser.error("--taichi-cpu-threads must be positive")
    if args.julia_threads is not None:
        if not args.julia_pipeline:
            parser.error("--julia-threads requires --julia-pipeline")
        if args.julia_threads < 1:
            parser.error("--julia-threads must be positive")
    if args.julia_static_cache and not args.julia_pipeline:
        parser.error("--julia-static-cache requires --julia-pipeline")
    if args.julia_static_cache and args.legacy_mesh_edges:
        parser.error("--julia-static-cache cannot be combined with --legacy-mesh-edges")
    if args.julia_pipeline:
        if cpu_stage_selected or args.taichi_vulkan_float32 or args.taichi_cpu_threads is not None:
            parser.error("--julia-pipeline cannot be combined with Taichi options; each runs in its own environment")
        if args.no_reuse_camera_transforms:
            parser.error("--no-reuse-camera-transforms has no effect with --julia-pipeline")
    return args


def create_julia_pipeline(threads: int, *, cache_static: bool = False) -> JuliaRenderPipeline:
    """Start the Julia backend, turning any startup failure into a short message instead of a traceback."""
    from Animation.ported_demos.julia_pipeline_backend import JuliaRenderPipeline, JuliaUnavailableError

    try:
        if cache_static:
            backend = JuliaRenderPipeline(threads=threads, cache_static=True)
        else:
            backend = JuliaRenderPipeline(threads=threads)
    except JuliaUnavailableError as error:
        raise SystemExit(f"Cannot start the Julia pipeline: {error}") from error
    print(
        f"Julia {backend.julia_version} started with {backend.thread_count} thread(s) "
        f"in {backend.initialization_ns / 1e9:.1f} s; the first frame also pays JIT compilation."
    )
    if backend.compatibility_warning:
        print(f"Warning: {backend.compatibility_warning}", file=sys.stderr)
    if backend.thread_count > 1:
        print(
            "Warning: multithreaded Julia needs JuliaCall signal handling, so Ctrl-C will not raise "
            "KeyboardInterrupt in this process; close the window to exit.",
            file=sys.stderr,
        )
    return backend


def build_ui(
    context: dcg.Context, *, world_module: ModuleType | None = None,
    output_directory: Path = REPO_ROOT / "profiling-output" / "town",
    exact_test_backend: ExactTestBackend | None = None,
    broad_phase_backend: BroadPhaseBackend | None = None,
    projection_backend: ProjectionBackend | None = None,
    reuse_camera_transforms: bool = True,
    legacy_mesh_edges: bool = False,
    pipeline_backend: PipelineBackend | None = None,
) -> tuple[host.HotReloadTownController, ProfilingPanel]:
    telemetry = RenderTelemetry(enabled=any((
        exact_test_backend is not None,
        broad_phase_backend is not None,
        projection_backend is not None,
        pipeline_backend is not None,
    )))
    controller = host.build_ui(
        context, telemetry=telemetry, use_sweep_and_prune=USE_SWEEP_AND_PRUNE,
        primary=False, world_module=world_module, exact_test_backend=exact_test_backend,
        broad_phase_backend=broad_phase_backend, projection_backend=projection_backend,
        reuse_camera_transforms=reuse_camera_transforms,
        legacy_mesh_edges=legacy_mesh_edges,
        pipeline_backend=pipeline_backend,
    )
    panel = ProfilingPanel(
        context, telemetry, output_directory=output_directory,
    )
    panel.window.x = host.VIEW_W + 80
    panel.window.y = 0
    panel.window.height = "filly"
    return controller, panel


def main(
    *, world_module: ModuleType | None = None,
    output_directory: Path = REPO_ROOT / "profiling-output" / "town",
    title: str = "DCG Test Map - Town CPU profiling",
    argv: Sequence[str] | None = None,
) -> None:
    args = parse_args(argv)
    pipeline_backend = None
    if args.julia_pipeline:
        if args.julia_static_cache:
            pipeline_backend = create_julia_pipeline(args.julia_threads or 1, cache_static=True)
        else:
            pipeline_backend = create_julia_pipeline(args.julia_threads or 1)
        title += f" - Julia pipeline ({pipeline_backend.thread_count} thread(s))"
    cpu_threads = args.taichi_cpu_threads if args.taichi_cpu_threads is not None else 1
    cpu_stages_selected = (
        args.taichi_exact_tests or args.taichi_projection or args.taichi_broad_phase
    )
    runtime = None
    exact_test_backend = None
    projection_backend = None
    broad_phase_backend = None
    if cpu_stages_selected or args.taichi_vulkan_float32:
        from Animation.ported_demos.taichi_exact_backend import TaichiRuntime

        runtime = TaichiRuntime(
            vulkan_float32=args.taichi_vulkan_float32,
            cpu_threads=cpu_threads,
        )
    if args.taichi_exact_tests or args.taichi_vulkan_float32:
        from Animation.ported_demos.taichi_exact_backend import TaichiExactBackend

        exact_test_backend = TaichiExactBackend(
            vulkan_float32=args.taichi_vulkan_float32,
            cpu_threads=cpu_threads,
            runtime=runtime,
        )
    if args.taichi_projection or args.taichi_broad_phase:
        from Animation.ported_demos.taichi_stage_backend import (
            TaichiBroadPhaseBackend,
            TaichiProjectionBackend,
        )

        if runtime is None:
            raise RuntimeError("Taichi CPU stage selection did not create its shared runtime")
        if args.taichi_projection:
            projection_backend = TaichiProjectionBackend(runtime)
        if args.taichi_broad_phase:
            broad_phase_backend = TaichiBroadPhaseBackend(runtime)

    if args.taichi_exact_tests or args.taichi_vulkan_float32:
        if args.taichi_vulkan_float32:
            title += " - experimental Vulkan float32"
        elif cpu_threads != 1:
            title += f" - Taichi CPU up to {cpu_threads} threads"
    selected_stages = [
        stage for enabled, stage in (
            (args.taichi_projection, "projection"),
            (args.taichi_broad_phase, "broad phase"),
            (args.taichi_exact_tests, "exact tests"),
        ) if enabled
    ]
    if selected_stages and not args.taichi_vulkan_float32:
        title += " - Taichi CPU " + ", ".join(selected_stages)
    if args.legacy_mesh_edges:
        title += " - legacy mesh edges"

    context = dcg.Context()
    context.viewport.initialize(
        title=title,
        width=host.VIEW_W + 740, height=host.VIEW_H + 340,
    )
    controller, panel = build_ui(
        context,
        world_module=world_module,
        output_directory=output_directory,
        exact_test_backend=exact_test_backend,
        projection_backend=projection_backend,
        broad_phase_backend=broad_phase_backend,
        reuse_camera_transforms=not args.no_reuse_camera_transforms,
        legacy_mesh_edges=args.legacy_mesh_edges,
        pipeline_backend=pipeline_backend,
    )
    try:
        while context.running:
            panel.process_actions()
            revision = controller.viewport.last_render_revision
            try:
                controller.render_if_needed()
            except Exception as error:
                panel.message.value = f"Rebuild failed: {type(error).__name__}: {error}"
                traceback.print_exc()
                # Retry only after the next user invalidation, not every idle frame.
                controller.viewport._dirty = False
            panel.refresh(rebuilt=controller.viewport.last_render_revision != revision)
            context.viewport.render_frame()
    finally:
        panel.shutdown()


if __name__ == "__main__":
    main()
