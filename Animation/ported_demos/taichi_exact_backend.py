"""Launch-owned Taichi backend adapter for renderer exact overlap tests."""

from __future__ import annotations

from importlib import import_module
from time import perf_counter_ns
from typing import Sequence
import warnings

from Animation.draw_in_window_3d_framework.scene import (
    ExactTestOutcome,
    FrameContext,
    ProjectedRenderEntry,
    _python_exact_test_outcome,
)


class TaichiRuntime:
    """Launch-owned process-global Taichi configuration shared by CPU stages."""

    def __init__(
        self, *, vulkan_float32: bool = False, cpu_threads: int = 1,
        label: str = "Taichi stages",
    ) -> None:
        if cpu_threads < 1:
            raise ValueError("cpu_threads must be positive")
        if vulkan_float32 and cpu_threads != 1:
            raise ValueError("cpu_threads cannot be used with Vulkan")
        self.vulkan_float32 = vulkan_float32
        self.cpu_threads = cpu_threads
        self.label = label
        self.evaluator = None
        self.taichi_errors: tuple[type[BaseException], ...] = ()
        self.diagnostic = ""
        start = perf_counter_ns()
        try:
            evaluator = import_module("Animation.ported_demos.taichi_exact_eval")
        except ImportError as error:
            self.initialization_ns = perf_counter_ns() - start
            self.disable(f"{label} unavailable: {type(error).__name__}: {error}")
            return

        self.taichi_errors = tuple(
            error_type
            for error_type in (
                getattr(evaluator.ti, "TaichiRuntimeError", None),
                getattr(evaluator.ti, "TaichiCompilationError", None),
                getattr(evaluator.ti, "TaichiSyntaxError", None),
                getattr(evaluator.ti, "TaichiTypeError", None),
                getattr(evaluator.ti, "TaichiAssertionError", None),
            )
            if isinstance(error_type, type) and issubclass(error_type, BaseException)
        )
        if vulkan_float32:
            self.taichi_errors += (RuntimeError,)
        try:
            options = {} if vulkan_float32 else {"cpu_max_num_threads": cpu_threads}
            arch = evaluator.ti.vulkan if vulkan_float32 else evaluator.ti.cpu
            evaluator.ti.init(
                arch=arch,
                default_fp=evaluator.ti.f32 if vulkan_float32 else evaluator.ti.f64,
                fast_math=False,
                offline_cache=False,
                enable_fallback=False,
                **options,
            )
            if vulkan_float32 and evaluator.ti.lang.impl.current_cfg().arch != arch:
                raise RuntimeError("Taichi did not initialize the requested Vulkan backend")
        except (ImportError, RuntimeError) as error:
            self.initialization_ns = perf_counter_ns() - start
            self.disable(
                f"{label} could not initialize: {type(error).__name__}: {error}"
            )
            return
        except self.taichi_errors as error:
            self.initialization_ns = perf_counter_ns() - start
            self.disable(
                f"{label} could not initialize: {type(error).__name__}: {error}"
            )
            return

        self.initialization_ns = perf_counter_ns() - start
        self.evaluator = evaluator

    @property
    def enabled(self) -> bool:
        return self.evaluator is not None

    def disable(self, diagnostic: str) -> None:
        self.evaluator = None
        self.diagnostic = diagnostic
        warnings.warn(diagnostic, RuntimeWarning, stacklevel=2)


class TaichiExactBackend:
    """Initialize Taichi once and fall back to complete Python batches on backend failure."""

    def __init__(
        self, *, vulkan_float32: bool = False, cpu_threads: int | None = None,
        runtime: TaichiRuntime | None = None,
    ) -> None:
        if cpu_threads is None:
            cpu_threads = runtime.cpu_threads if runtime is not None else 1
        if cpu_threads < 1:
            raise ValueError("cpu_threads must be positive")
        if vulkan_float32 and cpu_threads != 1:
            raise ValueError("cpu_threads cannot be used with Vulkan")
        self.runtime = runtime or TaichiRuntime(
            vulkan_float32=vulkan_float32, cpu_threads=cpu_threads,
            label="Taichi exact tests",
        )
        if self.runtime.vulkan_float32 != vulkan_float32:
            raise ValueError("Exact backend mode must match its shared Taichi runtime")
        self._evaluator = self.runtime.evaluator
        self._vulkan_float32 = vulkan_float32
        self._cpu_threads = cpu_threads
        self._taichi_errors = self.runtime.taichi_errors
        self._disabled_diagnostic = self.runtime.diagnostic
        self._initialization_ns = self.runtime.initialization_ns
        self._first_use_ns = 0

    @property
    def enabled(self) -> bool:
        return self._evaluator is not None

    def _disable(self, diagnostic: str) -> None:
        self._evaluator = None
        self._disabled_diagnostic = diagnostic
        warnings.warn(diagnostic, RuntimeWarning, stacklevel=2)

    @staticmethod
    def _python_outcome(
        entries: Sequence[ProjectedRenderEntry],
        candidate_pairs: Sequence[tuple[int, int]],
        frame: FrameContext,
        *,
        overlap_area_epsilon: float,
        depth_epsilon: float,
        diagnostic: str,
        initialization_ns: int,
        first_use_ns: int,
        fallback: bool,
    ) -> ExactTestOutcome:
        pair_count = len(candidate_pairs)
        return _python_exact_test_outcome(
            entries,
            candidate_pairs,
            frame,
            overlap_area_epsilon=overlap_area_epsilon,
            depth_epsilon=depth_epsilon,
            fallback_pair_count=pair_count if fallback else 0,
            diagnostic=diagnostic,
            initialization_ns=initialization_ns,
            first_use_ns=first_use_ns,
        )

    def test_overlaps(
        self,
        entries: Sequence[ProjectedRenderEntry],
        candidate_pairs: Sequence[tuple[int, int]],
        frame: FrameContext,
        *,
        overlap_area_epsilon: float,
        depth_epsilon: float,
    ) -> ExactTestOutcome:
        if self._evaluator is None:
            return self._python_outcome(
                entries,
                candidate_pairs,
                frame,
                overlap_area_epsilon=overlap_area_epsilon,
                depth_epsilon=depth_epsilon,
                diagnostic=self._disabled_diagnostic,
                initialization_ns=self._initialization_ns,
                first_use_ns=self._first_use_ns,
                fallback=bool(self._disabled_diagnostic),
            )

        start = perf_counter_ns()
        try:
            if self._vulkan_float32:
                result = self._evaluator.evaluate(
                    entries, candidate_pairs, frame, overlap_area_epsilon,
                    dtype=self._evaluator.np.float32,
                )
            else:
                result = self._evaluator.evaluate(
                    entries, candidate_pairs, frame, overlap_area_epsilon,
                )
        except self._taichi_errors as error:
            first_use_ns = perf_counter_ns() - start
            if not self._first_use_ns:
                self._first_use_ns = first_use_ns
            diagnostic = (
                f"Taichi exact tests disabled after {type(error).__name__}: {error}; "
                "the incomplete batch was discarded and evaluated in Python"
            )
            self._disable(diagnostic)
            return self._python_outcome(
                entries,
                candidate_pairs,
                frame,
                overlap_area_epsilon=overlap_area_epsilon,
                depth_epsilon=depth_epsilon,
                diagnostic=diagnostic,
                initialization_ns=self._initialization_ns,
                first_use_ns=self._first_use_ns,
                fallback=True,
            )

        elapsed_ns = perf_counter_ns() - start
        if not self._first_use_ns:
            self._first_use_ns = elapsed_ns
        edges = result.edges(candidate_pairs, depth_epsilon)
        python_pairs = result.fallback_pairs
        taichi_pairs = len(candidate_pairs) - python_pairs
        diagnostic = (
            f"{python_pairs} unsupported pair(s) evaluated in Python"
            if python_pairs
            else ""
        )
        if self._vulkan_float32:
            warning = "Experimental Vulkan float32: overlap ordering may be inaccurate"
            diagnostic = f"{warning}; {diagnostic}" if diagnostic else warning
        elif self._cpu_threads != 1:
            mode = f"Taichi CPU: up to {self._cpu_threads} threads"
            diagnostic = f"{mode}; {diagnostic}" if diagnostic else mode
        return ExactTestOutcome(
            edges=edges,
            exact_backend=(
                "mixed" if taichi_pairs and python_pairs
                else "taichi" if taichi_pairs
                else "python"
            ),
            taichi_pair_count=taichi_pairs,
            python_pair_count=python_pairs,
            fallback_pair_count=python_pairs,
            diagnostic=diagnostic,
            initialization_ns=self._initialization_ns,
            first_use_ns=self._first_use_ns,
        )
