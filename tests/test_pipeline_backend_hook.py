from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import dearcygui as dcg
import numpy as np
import pytest

from Animation.draw_in_window_3d_framework import (
    Camera3D,
    CpuRenderer3D,
    FrameContext,
    OverlapDepthSorter,
    StageMeasurements,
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


@pytest.mark.parametrize(
    "argv",
    (
        ["--julia-threads", "4"],
        ["--julia-pipeline", "--julia-threads", "0"],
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


def test_launcher_hands_the_julia_backend_to_the_ui(monkeypatch) -> None:
    backend = SimpleNamespace(thread_count=3)
    seen: dict[str, object] = {}
    titles: list[str] = []
    context = SimpleNamespace(viewport=SimpleNamespace(initialize=lambda **kwargs: titles.append(kwargs["title"])), running=False)

    def create(threads: int):
        seen["threads"] = threads
        return backend

    def build_ui(_context, **kwargs):
        seen.update(kwargs)
        return object(), SimpleNamespace(shutdown=lambda: None)

    monkeypatch.setattr(launcher.dcg, "Context", lambda: context)
    monkeypatch.setattr(launcher, "create_julia_pipeline", create)
    monkeypatch.setattr(launcher, "build_ui", build_ui)
    launcher.main(argv=["--julia-pipeline", "--julia-threads", "3"])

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
