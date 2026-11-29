from __future__ import annotations

from types import SimpleNamespace

import pytest

import dearcygui as dcg
from Animation.draw_in_window_3d_framework import CpuRenderer3D, OverlapDepthSorter
from Animation.ported_demos import taichi_exact_backend
from Animation.ported_demos import town_hot_reload_profiling
from Animation.ported_demos import town_hot_reload_world
from Animation.ported_demos.benchmark_pipeline import build_fixture


class FakeTaichiRuntimeError(RuntimeError):
    pass


class FakeTaichi:
    cpu = object()
    f64 = object()
    vulkan = object()
    f32 = object()
    TaichiRuntimeError = FakeTaichiRuntimeError
    TaichiCompilationError = type("FakeTaichiCompilationError", (Exception,), {})

    def __init__(self, *, init_error: Exception | None = None) -> None:
        self.init_error = init_error
        self.init_calls = 0
        self.init_options = {}
        self.lang = SimpleNamespace(impl=SimpleNamespace(current_cfg=lambda: SimpleNamespace(arch=self.vulkan)))

    def init(self, **kwargs) -> None:
        self.init_calls += 1
        self.init_options = kwargs
        if self.init_error is not None:
            raise self.init_error


class FakeEvaluation:
    def __init__(self, edges, fallback_pairs: int) -> None:
        self.fallback_pairs = fallback_pairs
        self._edges = edges

    def edges(self, _pairs, _depth_epsilon):
        return self._edges


def projected_fixture():
    fixture = build_fixture(100, include_lines=False)
    renderer = CpuRenderer3D()
    entries, _ = renderer.project_packets(
        renderer.collect_packets(fixture.scene, fixture.frame),
        fixture.frame,
    )
    expected_edges = OverlapDepthSorter().test_overlaps(
        entries,
        OverlapDepthSorter().generate_candidates(entries)[0],
        fixture.frame,
    )
    return fixture, entries, expected_edges


def install_fake_evaluator(monkeypatch, evaluator) -> None:
    monkeypatch.setattr(taichi_exact_backend, "import_module", lambda _name: evaluator)


def test_default_profiling_option_keeps_python_backend_without_initializing_taichi(monkeypatch) -> None:
    def unexpected_import(_name):
        raise AssertionError("Taichi evaluator must not be imported by the default launch path")

    monkeypatch.setattr(taichi_exact_backend, "import_module", unexpected_import)

    assert not town_hot_reload_profiling.parse_args([]).taichi_exact_tests
    assert town_hot_reload_profiling.parse_args(["--taichi-exact-tests"]).taichi_exact_tests
    assert town_hot_reload_profiling.parse_args(["--taichi-vulkan-float32"]).taichi_vulkan_float32
    with pytest.raises(SystemExit):
        town_hot_reload_profiling.parse_args(["--taichi-exact-tests", "--taichi-vulkan-float32"])
    assert not town_hot_reload_profiling.parse_args([]).no_reuse_camera_transforms
    assert town_hot_reload_profiling.parse_args(["--no-reuse-camera-transforms"]).no_reuse_camera_transforms
    assert OverlapDepthSorter().exact_test_backend is None
    context = SimpleNamespace(viewport=SimpleNamespace(initialize=lambda **_kwargs: None), running=False)
    panel = SimpleNamespace(shutdown=lambda: None)
    monkeypatch.setattr(town_hot_reload_profiling.dcg, "Context", lambda: context)
    monkeypatch.setattr(
        town_hot_reload_profiling, "build_ui",
        lambda _context, **_kwargs: (object(), panel),
    )
    town_hot_reload_profiling.main(argv=[])


def test_cpu_stage_options_are_independent_and_share_thread_configuration() -> None:
    projection = town_hot_reload_profiling.parse_args(
        ["--taichi-projection", "--taichi-cpu-threads", "8"],
    )
    broad_phase = town_hot_reload_profiling.parse_args(
        ["--taichi-broad-phase", "--taichi-cpu-threads", "4"],
    )
    combined = town_hot_reload_profiling.parse_args(
        ["--taichi-projection", "--taichi-broad-phase", "--taichi-exact-tests"],
    )
    assert projection.taichi_projection and projection.taichi_cpu_threads == 8
    assert broad_phase.taichi_broad_phase and broad_phase.taichi_cpu_threads == 4
    assert combined.taichi_projection and combined.taichi_broad_phase and combined.taichi_exact_tests


@pytest.mark.parametrize(
    "argv",
    (
        ["--taichi-cpu-threads", "8"],
        ["--taichi-projection", "--taichi-vulkan-float32"],
        ["--taichi-broad-phase", "--taichi-vulkan-float32"],
        ["--taichi-projection", "--taichi-cpu-threads", "0"],
        ["--taichi-broad-phase", "--taichi-cpu-threads", "-1"],
    ),
)
def test_cpu_stage_options_reject_invalid_combinations(argv) -> None:
    with pytest.raises(SystemExit):
        town_hot_reload_profiling.parse_args(argv)


def test_vulkan_backend_uses_float32_and_identifies_experimental_mode(monkeypatch) -> None:
    fixture, entries, expected_edges = projected_fixture()
    fake_ti = FakeTaichi()
    float32 = object()
    calls = []

    def evaluate(*_args, **kwargs):
        calls.append(kwargs)
        return FakeEvaluation(expected_edges, fallback_pairs=0)

    install_fake_evaluator(monkeypatch, SimpleNamespace(
        ti=fake_ti, np=SimpleNamespace(float32=float32), evaluate=evaluate,
    ))
    backend = taichi_exact_backend.TaichiExactBackend(vulkan_float32=True)
    result = OverlapDepthSorter(exact_test_backend=backend).sort(entries, fixture.frame)
    assert fake_ti.init_options["arch"] is fake_ti.vulkan
    assert fake_ti.init_options["default_fp"] is fake_ti.f32
    assert fake_ti.init_options["enable_fallback"] is False
    assert "cpu_max_num_threads" not in fake_ti.init_options
    assert calls == [{"dtype": float32}]
    assert result.sort_stats is not None
    assert result.sort_stats.exact_backend == "taichi"
    assert result.sort_stats.taichi_pair_count == result.sort_stats.exact_test_count
    assert "Experimental Vulkan float32" in result.sort_stats.backend_diagnostic


def test_vulkan_runtime_failure_discards_batch(monkeypatch) -> None:
    fixture, entries, _ = projected_fixture()
    fake_ti = FakeTaichi()

    def fail(*_args, **_kwargs):
        raise RuntimeError("Vulkan kernel failed")

    install_fake_evaluator(monkeypatch, SimpleNamespace(
        ti=fake_ti, np=SimpleNamespace(float32=object()), evaluate=fail,
    ))
    backend = taichi_exact_backend.TaichiExactBackend(vulkan_float32=True)
    with pytest.warns(RuntimeWarning, match="incomplete batch was discarded"):
        result = OverlapDepthSorter(exact_test_backend=backend).sort(entries, fixture.frame)
    assert result.sort_stats is not None
    assert result.sort_stats.exact_backend == "python"
    assert result.sort_stats.fallback_pair_count == result.sort_stats.exact_test_count
    assert "Vulkan kernel failed" in result.sort_stats.backend_diagnostic


def test_vulkan_unexpected_architecture_falls_back_to_python(monkeypatch) -> None:
    fake_ti = FakeTaichi()
    fake_ti.lang.impl.current_cfg = lambda: SimpleNamespace(arch=fake_ti.cpu)
    install_fake_evaluator(monkeypatch, SimpleNamespace(ti=fake_ti))
    with pytest.warns(RuntimeWarning, match="did not initialize the requested Vulkan backend"):
        backend = taichi_exact_backend.TaichiExactBackend(vulkan_float32=True)
    assert not backend.enabled


def test_profiling_main_routes_vulkan_option(monkeypatch) -> None:
    received = {}
    context = SimpleNamespace(
        viewport=SimpleNamespace(initialize=lambda **kwargs: received.update(kwargs)), running=False,
    )
    panel = SimpleNamespace(shutdown=lambda: None)
    backend = object()
    monkeypatch.setattr(town_hot_reload_profiling.dcg, "Context", lambda: context)
    monkeypatch.setattr(
        taichi_exact_backend, "TaichiExactBackend",
        lambda **kwargs: received.update(kwargs) or backend,
    )
    monkeypatch.setattr(
        town_hot_reload_profiling, "build_ui",
        lambda _context, **kwargs: (received.update(kwargs) or object(), panel),
    )
    town_hot_reload_profiling.main(argv=["--taichi-vulkan-float32"])
    assert received["vulkan_float32"] is True
    assert received["exact_test_backend"] is backend
    assert "experimental Vulkan float32" in received["title"]


def test_cpu_stages_share_one_launch_runtime(monkeypatch) -> None:
    from Animation.ported_demos import taichi_stage_backend

    calls = []
    runtime = object()
    exact = object()
    projection = object()
    broad_phase = object()
    context = SimpleNamespace(
        viewport=SimpleNamespace(initialize=lambda **kwargs: calls.append(("viewport", kwargs))),
        running=False,
    )
    panel = SimpleNamespace(shutdown=lambda: None)
    monkeypatch.setattr(town_hot_reload_profiling.dcg, "Context", lambda: context)
    monkeypatch.setattr(taichi_exact_backend, "TaichiRuntime", lambda **kwargs: calls.append(("runtime", kwargs)) or runtime)
    monkeypatch.setattr(taichi_exact_backend, "TaichiExactBackend", lambda **kwargs: calls.append(("exact", kwargs)) or exact)
    monkeypatch.setattr(
        taichi_stage_backend, "TaichiProjectionBackend",
        lambda value: calls.append(("projection", value)) or projection,
    )
    monkeypatch.setattr(
        taichi_stage_backend, "TaichiBroadPhaseBackend",
        lambda value: calls.append(("broad", value)) or broad_phase,
    )
    monkeypatch.setattr(
        town_hot_reload_profiling, "build_ui",
        lambda _context, **kwargs: calls.append(("build_ui", kwargs)) or (object(), panel),
    )

    town_hot_reload_profiling.main(argv=[
        "--taichi-exact-tests", "--taichi-projection", "--taichi-broad-phase",
        "--taichi-cpu-threads", "8",
    ])

    assert [kind for kind, _ in calls].count("runtime") == 1
    assert calls[[kind for kind, _ in calls].index("runtime")][1]["cpu_threads"] == 8
    assert calls[[kind for kind, _ in calls].index("exact")][1]["runtime"] is runtime
    assert calls[[kind for kind, _ in calls].index("projection")][1] is runtime
    assert calls[[kind for kind, _ in calls].index("broad")][1] is runtime
    build_options = calls[[kind for kind, _ in calls].index("build_ui")][1]
    assert build_options["exact_test_backend"] is exact
    assert build_options["projection_backend"] is projection
    assert build_options["broad_phase_backend"] is broad_phase


@pytest.mark.parametrize(
    "argv",
    (
        ["--taichi-cpu-threads", "8"],
        ["--taichi-exact-tests", "--taichi-cpu-threads", "0"],
        ["--taichi-exact-tests", "--taichi-cpu-threads", "-1"],
        ["--taichi-vulkan-float32", "--taichi-cpu-threads", "8"],
    ),
)
def test_cpu_thread_option_rejects_invalid_combinations(argv) -> None:
    with pytest.raises(SystemExit):
        town_hot_reload_profiling.parse_args(argv)


def test_eight_thread_cpu_backend_and_profiling_routing(monkeypatch) -> None:
    fixture, entries, expected_edges = projected_fixture()
    fake_ti = FakeTaichi()
    install_fake_evaluator(monkeypatch, SimpleNamespace(
        ti=fake_ti, evaluate=lambda *_args: FakeEvaluation(expected_edges, fallback_pairs=1),
    ))
    backend = taichi_exact_backend.TaichiExactBackend(cpu_threads=8)
    result = OverlapDepthSorter(exact_test_backend=backend).sort(entries, fixture.frame)
    assert fake_ti.init_options["arch"] is fake_ti.cpu
    assert fake_ti.init_options["default_fp"] is fake_ti.f64
    assert fake_ti.init_options["cpu_max_num_threads"] == 8
    assert result.sort_stats is not None
    assert result.sort_stats.exact_backend == "mixed"
    assert "up to 8 threads" in result.sort_stats.backend_diagnostic
    assert "unsupported pair" in result.sort_stats.backend_diagnostic

    received = {}
    context = SimpleNamespace(
        viewport=SimpleNamespace(initialize=lambda **kwargs: received.update(kwargs)), running=False,
    )
    panel = SimpleNamespace(shutdown=lambda: None)
    monkeypatch.setattr(town_hot_reload_profiling.dcg, "Context", lambda: context)
    monkeypatch.setattr(
        taichi_exact_backend, "TaichiExactBackend",
        lambda **kwargs: received.update(kwargs) or backend,
    )
    monkeypatch.setattr(
        town_hot_reload_profiling, "build_ui",
        lambda _context, **kwargs: (received.update(kwargs) or object(), panel),
    )
    town_hot_reload_profiling.main(argv=["--taichi-exact-tests", "--taichi-cpu-threads", "8"])
    assert received["cpu_threads"] == 8
    assert received["exact_test_backend"] is backend
    assert "up to 8 threads" in received["title"]


@pytest.mark.parametrize("argv,expected", (([], True), (["--no-reuse-camera-transforms"], False)))
def test_profiling_main_routes_camera_transform_option(monkeypatch, argv, expected) -> None:
    received = {}
    context = SimpleNamespace(viewport=SimpleNamespace(initialize=lambda **_kwargs: None), running=False)
    panel = SimpleNamespace(shutdown=lambda: None)
    monkeypatch.setattr(town_hot_reload_profiling.dcg, "Context", lambda: context)

    def build_ui(_context, **kwargs):
        received.update(kwargs)
        return object(), panel

    monkeypatch.setattr(town_hot_reload_profiling, "build_ui", build_ui)
    town_hot_reload_profiling.main(argv=argv)

    assert received["reuse_camera_transforms"] is expected


def test_taichi_backend_reports_mixed_pair_counts_and_reuses_runtime(monkeypatch) -> None:
    fixture, entries, expected_edges = projected_fixture()
    fake_ti = FakeTaichi()
    evaluate_calls = 0

    def evaluate(*_args):
        nonlocal evaluate_calls
        evaluate_calls += 1
        return FakeEvaluation(expected_edges, fallback_pairs=1)

    install_fake_evaluator(monkeypatch, SimpleNamespace(ti=fake_ti, evaluate=evaluate))
    backend = taichi_exact_backend.TaichiExactBackend()
    sorter = OverlapDepthSorter(exact_test_backend=backend)

    first = sorter.sort(entries, fixture.frame)
    first_stats = first.sort_stats
    second = sorter.sort(entries, fixture.frame)
    second_stats = second.sort_stats

    assert fake_ti.init_calls == 1
    assert fake_ti.init_options["cpu_max_num_threads"] == 1
    assert evaluate_calls == 2
    assert first_stats is not None and second_stats is not None
    assert first_stats.exact_backend == "mixed"
    assert first_stats.taichi_pair_count + first_stats.python_pair_count == first_stats.exact_test_count
    assert first_stats.taichi_pair_count > 0
    assert first_stats.python_pair_count == first_stats.fallback_pair_count == 1
    assert "unsupported pair" in first_stats.backend_diagnostic
    assert second_stats.backend_first_use_ns == first_stats.backend_first_use_ns


def test_taichi_runtime_failure_discards_batch_and_disables_future_calls(monkeypatch) -> None:
    fixture, entries, expected_edges = projected_fixture()
    fake_ti = FakeTaichi()
    evaluate_calls = 0

    def fail_evaluate(*_args):
        nonlocal evaluate_calls
        evaluate_calls += 1
        raise FakeTaichiRuntimeError("kernel launch failed")

    install_fake_evaluator(
        monkeypatch,
        SimpleNamespace(ti=fake_ti, evaluate=fail_evaluate),
    )
    with pytest.warns(RuntimeWarning, match="incomplete batch was discarded"):
        backend = taichi_exact_backend.TaichiExactBackend()
        sorter = OverlapDepthSorter(exact_test_backend=backend)
        first = sorter.sort(entries, fixture.frame)
        second = sorter.sort(entries, fixture.frame)

    assert evaluate_calls == 1
    assert fake_ti.init_calls == 1
    for result in (first, second):
        assert result.sort_stats is not None
        assert result.sort_stats.exact_backend == "python"
        assert result.sort_stats.taichi_pair_count == 0
        assert result.sort_stats.python_pair_count == result.sort_stats.exact_test_count
        assert result.sort_stats.fallback_pair_count == result.sort_stats.exact_test_count
        assert "kernel launch failed" in result.sort_stats.backend_diagnostic
        assert [entry.stable_index for entry in result.entries] == [
            entry.stable_index for entry in OverlapDepthSorter().sort(entries, fixture.frame).entries
        ]
    assert first.sort_stats is not None
    assert first.sort_stats.backend_first_use_ns > 0


def test_taichi_initialization_failure_uses_python(monkeypatch) -> None:
    fixture, entries, _ = projected_fixture()
    fake_ti = FakeTaichi(init_error=RuntimeError("CPU runtime unavailable"))
    evaluate_calls = 0

    def unexpected_evaluate(*_args):
        nonlocal evaluate_calls
        evaluate_calls += 1
        raise AssertionError("failed initialization must not run Taichi")

    install_fake_evaluator(
        monkeypatch,
        SimpleNamespace(ti=fake_ti, evaluate=unexpected_evaluate),
    )
    with pytest.warns(RuntimeWarning, match="could not initialize"):
        backend = taichi_exact_backend.TaichiExactBackend()
    result = OverlapDepthSorter(exact_test_backend=backend).sort(entries, fixture.frame)

    assert evaluate_calls == 0
    assert result.sort_stats is not None
    assert result.sort_stats.exact_backend == "python"
    assert result.sort_stats.python_pair_count == result.sort_stats.exact_test_count
    assert result.sort_stats.fallback_pair_count == result.sort_stats.exact_test_count
    assert "CPU runtime unavailable" in result.sort_stats.backend_diagnostic


def test_missing_taichi_dependency_is_reported_and_uses_python(monkeypatch) -> None:
    fixture, entries, _ = projected_fixture()

    def missing_dependency(_name):
        raise ModuleNotFoundError("No module named 'taichi'", name="taichi")

    monkeypatch.setattr(taichi_exact_backend, "import_module", missing_dependency)
    with pytest.warns(RuntimeWarning, match="Taichi exact tests unavailable"):
        backend = taichi_exact_backend.TaichiExactBackend()
    result = OverlapDepthSorter(exact_test_backend=backend).sort(entries, fixture.frame)

    assert result.sort_stats is not None
    assert result.sort_stats.exact_backend == "python"
    assert result.sort_stats.python_pair_count == result.sort_stats.exact_test_count
    assert result.sort_stats.fallback_pair_count == result.sort_stats.exact_test_count
    assert "ModuleNotFoundError" in result.sort_stats.backend_diagnostic


def test_unrecognized_evaluator_error_is_not_swallowed(monkeypatch) -> None:
    fixture, entries, _ = projected_fixture()
    fake_ti = FakeTaichi()

    def fail_with_application_error(*_args):
        raise ValueError("invalid projected entry")

    install_fake_evaluator(
        monkeypatch,
        SimpleNamespace(ti=fake_ti, evaluate=fail_with_application_error),
    )
    backend = taichi_exact_backend.TaichiExactBackend()
    sorter = OverlapDepthSorter(exact_test_backend=backend)

    with pytest.raises(ValueError, match="invalid projected entry"):
        sorter.sort(entries, fixture.frame)


def test_backend_instance_survives_world_reload(monkeypatch, tmp_path) -> None:
    fake_ti = FakeTaichi()
    install_fake_evaluator(
        monkeypatch,
        SimpleNamespace(ti=fake_ti, evaluate=lambda *_args: None),
    )
    backend = taichi_exact_backend.TaichiExactBackend()
    projection_backend = object()
    broad_phase_backend = object()
    context = dcg.Context()
    controller, panel = town_hot_reload_profiling.build_ui(
        context,
        world_module=town_hot_reload_world,
        exact_test_backend=backend,
        projection_backend=projection_backend,
        broad_phase_backend=broad_phase_backend,
        reuse_camera_transforms=False,
        output_directory=tmp_path,
    )
    sorter = controller.viewport.renderer.sorter

    assert controller.viewport.telemetry is not None
    assert controller.viewport.telemetry.enabled
    controller._reload_world()

    assert controller.reload_status.value == "Reloaded world definition."
    assert controller.viewport.renderer.sorter is sorter
    assert sorter.exact_test_backend is backend
    assert sorter.broad_phase_backend is broad_phase_backend
    assert controller.viewport.renderer.projection_backend is projection_backend
    assert not controller.viewport.renderer.reuse_camera_transforms
    assert fake_ti.init_calls == 1
    panel.window.delete_item()


def test_legacy_mesh_edges_option_reaches_build_ui_alone_and_with_taichi_options(monkeypatch) -> None:
    assert not town_hot_reload_profiling.parse_args([]).legacy_mesh_edges
    combined = town_hot_reload_profiling.parse_args(
        ["--legacy-mesh-edges", "--taichi-projection", "--taichi-broad-phase"],
    )
    assert combined.legacy_mesh_edges and combined.taichi_projection and combined.taichi_broad_phase

    context = SimpleNamespace(viewport=SimpleNamespace(initialize=lambda **_kwargs: None), running=False)
    panel = SimpleNamespace(shutdown=lambda: None)
    calls = []
    monkeypatch.setattr(town_hot_reload_profiling.dcg, "Context", lambda: context)
    monkeypatch.setattr(
        town_hot_reload_profiling, "build_ui",
        lambda _context, **kwargs: calls.append(kwargs) or (object(), panel),
    )
    town_hot_reload_profiling.main(argv=["--legacy-mesh-edges"])
    town_hot_reload_profiling.main(argv=[])

    assert [options["legacy_mesh_edges"] for options in calls] == [True, False]
