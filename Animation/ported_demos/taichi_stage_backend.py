"""Optional Taichi adapters for projection/clipping and sweep candidate generation."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
import math
from time import perf_counter_ns
from typing import Sequence
import warnings

from Animation.draw_in_window_3d_framework.math3d import (
    ProjectedPolygon,
    Vec3,
)
from Animation.draw_in_window_3d_framework.scene import (
    BroadPhaseResult,
    FrameContext,
    _ProjectedBounds,
    ProjectedRenderEntry,
    StageBackendStats,
    _entry_screen_bounds,
    _polygon_entry_indices,
    _sweep_candidate_pairs,
)
from Animation.ported_demos.taichi_exact_backend import TaichiRuntime


MAX_POLYGON_VERTICES = 32
PROJECTION_EPSILON = 1e-5  # Matches ProjectionPipeline/clean_polygon default.
MAX_BROAD_PHASE_POLYGONS = 8192
MAX_BROAD_PHASE_PAIRS = 1_000_000


def _has_ambiguous_boundaries(
    bounds_by_index: dict[int, _ProjectedBounds],
    polygon_indices: tuple[int, ...],
    accelerated_indices: set[int],
) -> bool:
    # Conservative superset of every sweep comparison (min_x/min_x ordering, max_x/min_x
    # retention, max_y/min_y overlap): group each axis's distinct bound values into
    # clusters whose neighbours lie within twice the comparison tolerance. Any distinct
    # values that a pairwise check would call "close but not equal" share a cluster, so a
    # multi-value cluster touching an accelerated polygon is treated as ambiguous.
    # Sorting unique values keeps this O(n log n) instead of scanning the active list.
    if not accelerated_indices:
        return False
    x_values: dict[float, list[int]] = {}
    y_values: dict[float, list[int]] = {}
    for index in polygon_indices:
        item = bounds_by_index[index]
        x_values.setdefault(item.min_x, []).append(index)
        x_values.setdefault(item.max_x, []).append(index)
        y_values.setdefault(item.min_y, []).append(index)
        y_values.setdefault(item.max_y, []).append(index)
    for values in (x_values, y_values):
        ordered = sorted(values)
        cluster_accelerated = bool(ordered) and not accelerated_indices.isdisjoint(values[ordered[0]])
        for first, second in zip(ordered, ordered[1:]):
            tolerance = 2.0 * (1e-9 + 1e-10 * max(abs(first), abs(second)))
            second_accelerated = not accelerated_indices.isdisjoint(values[second])
            if second - first <= tolerance:
                if cluster_accelerated or second_accelerated:
                    return True
            else:
                cluster_accelerated = second_accelerated
    return False


@dataclass(frozen=True)
class ProjectedBatchItem:
    camera_points: tuple[Vec3, ...]
    projected: ProjectedPolygon | None
    culled: bool = False


@dataclass(frozen=True)
class ProjectionBatch:
    items: tuple[ProjectedBatchItem | None, ...]
    diagnostics: StageBackendStats


class _TaichiStageBackend:
    def __init__(self, runtime: TaichiRuntime, stage_name: str) -> None:
        self.runtime = runtime
        self.stage_name = stage_name
        self._evaluator = None
        self._diagnostic = runtime.diagnostic
        self._first_use_ns = 0
        if not runtime.enabled:
            return
        try:
            self._evaluator = import_module("Animation.ported_demos.taichi_stage_eval")
        except ImportError as error:
            self._disable(f"Taichi {stage_name} unavailable: {type(error).__name__}: {error}")

    @property
    def enabled(self) -> bool:
        return self._evaluator is not None

    @property
    def initialization_ns(self) -> int:
        return self.runtime.initialization_ns

    def _disable(self, diagnostic: str) -> None:
        self._evaluator = None
        self._diagnostic = diagnostic
        warnings.warn(diagnostic, RuntimeWarning, stacklevel=2)

    def _recognized_errors(self) -> tuple[type[BaseException], ...]:
        return self.runtime.taichi_errors

class TaichiProjectionBackend(_TaichiStageBackend):
    """Batch supported solid polygon projection; unsupported packets stay in Python."""

    def __init__(self, runtime: TaichiRuntime) -> None:
        super().__init__(runtime, "projection")

    def project(
        self,
        polygons: Sequence[tuple[Vec3, ...]],
        frame: FrameContext,
        cull_normals: Sequence[Vec3 | None] | None = None,
    ) -> ProjectionBatch:
        packing_start = perf_counter_ns()
        items: list[ProjectedBatchItem | None] = [None] * len(polygons)
        supported_indices = [
            index for index, points in enumerate(polygons)
            if 3 <= len(points) <= MAX_POLYGON_VERTICES
        ]
        unsupported_count = len(polygons) - len(supported_indices)
        if not supported_indices:
            return ProjectionBatch(
                tuple(items),
                StageBackendStats(
                    "python", 0, len(polygons), unsupported_count,
                    self._diagnostic, self.initialization_ns, self._first_use_ns,
                ),
            )
        if not self.enabled:
            diagnostic = self._diagnostic or "Taichi projection backend is unavailable"
            self._diagnostic = diagnostic
            return ProjectionBatch(
                tuple(items),
                StageBackendStats(
                    "python", 0, len(polygons), len(polygons), diagnostic,
                    self.initialization_ns, self._first_use_ns,
                ),
            )

        evaluator = self._evaluator
        np = evaluator.np
        count = len(supported_indices)
        max_vertices = max(len(polygons[index]) for index in supported_indices)
        padding = ((0.0, 0.0, 0.0),)
        flat_points: list[Vec3] = []
        point_counts: list[int] = []
        normal_rows: list[Vec3] = []
        flag_rows: list[int] = []
        for source_index in supported_indices:
            points = polygons[source_index]
            point_counts.append(len(points))
            flat_points.extend(points)
            flat_points.extend(padding * (max_vertices - len(points)))
            normal = cull_normals[source_index] if cull_normals is not None else None
            normal_rows.append(normal if normal is not None else padding[0])
            flag_rows.append(normal is not None)
        world_points = np.array(flat_points, dtype=np.float64).reshape(count, max_vertices, 3)
        vertex_counts = np.array(point_counts, dtype=np.int32)
        normals = np.array(normal_rows, dtype=np.float64)
        cull_flags = np.array(flag_rows, dtype=np.int32)

        camera = frame.camera
        viewport = frame.viewport
        yaw = math.radians(camera.yaw_deg)
        pitch = math.radians(camera.pitch_deg)
        camera_params = np.asarray((
            *camera.target,
            math.cos(yaw), math.sin(yaw),
            math.cos(pitch), math.sin(pitch),
            camera.distance(viewport),
            *viewport.center,
            camera.focal_length(viewport),
            viewport.width, viewport.height, camera.near_plane,
            *frame.eye,
            PROJECTION_EPSILON,
        ), dtype=np.float64)
        camera_points = np.zeros((count, max_vertices, 3), dtype=np.float64)
        screen_points = np.zeros((count, 64, 2), dtype=np.float64)
        screen_counts = np.zeros(count, dtype=np.int32)
        average_depths = np.zeros(count, dtype=np.float64)
        statuses = np.zeros(count, dtype=np.int32)
        packed = perf_counter_ns()
        kernel_start = packed
        try:
            evaluator.project_polygon_batch(
                world_points, vertex_counts, normals, cull_flags, camera_params,
                camera_points, screen_points, screen_counts, average_depths, statuses,
            )
            evaluator.ti.sync()
        except self._recognized_errors() as error:
            elapsed_ns = perf_counter_ns() - kernel_start
            self._disable(
                f"Taichi projection disabled after {type(error).__name__}: {error}; "
                "the incomplete batch was discarded and recomputed in Python"
            )
            return ProjectionBatch(
                tuple(items),
                StageBackendStats(
                    "python", 0, len(polygons), len(polygons), self._diagnostic,
                    self.initialization_ns, elapsed_ns,
                    packed - packing_start, elapsed_ns, 0,
                ),
            )

        kernel_ns = perf_counter_ns() - kernel_start
        if not self._first_use_ns:
            self._first_use_ns = perf_counter_ns() - packing_start
        reconstruction_start = perf_counter_ns()
        fallback_count = unsupported_count
        accelerated_count = 0
        status_list = statuses.tolist()
        count_list = screen_counts.tolist()
        depth_list = average_depths.tolist()
        projected_rows = np.flatnonzero(statuses == 1)
        projected_slot = {row: slot for slot, row in enumerate(projected_rows.tolist())}
        camera_offsets = [0]
        screen_offsets = [0]
        camera_flat: list[list[float]] = []
        screen_flat: list[list[float]] = []
        if len(projected_rows):
            row_vertex_counts = vertex_counts[projected_rows]
            row_screen_counts = screen_counts[projected_rows]
            camera_mask = np.arange(max_vertices) < row_vertex_counts[:, None]
            camera_flat = camera_points[projected_rows][camera_mask].tolist()
            camera_offsets = np.concatenate(([0], np.cumsum(row_vertex_counts))).tolist()
            max_screen_count = int(row_screen_counts.max())
            screen_mask = np.arange(max_screen_count) < row_screen_counts[:, None]
            screen_flat = screen_points[projected_rows, :max_screen_count][screen_mask].tolist()
            screen_offsets = np.concatenate(([0], np.cumsum(row_screen_counts))).tolist()
        for row, source_index in enumerate(supported_indices):
            status = status_list[row]
            if status < 0:
                fallback_count += 1
                continue
            if status == 2:
                items[source_index] = ProjectedBatchItem((), None, culled=True)
                accelerated_count += 1
                continue
            projected = None
            raw_camera: tuple[Vec3, ...] = ()
            slot = projected_slot.get(row)
            if slot is not None:
                raw_camera = tuple(map(tuple, camera_flat[camera_offsets[slot]:camera_offsets[slot + 1]]))
                if count_list[row] >= 3:
                    projected = ProjectedPolygon(
                        tuple(map(tuple, screen_flat[screen_offsets[slot]:screen_offsets[slot + 1]])),
                        depth_list[row],
                    )
            items[source_index] = ProjectedBatchItem(raw_camera, projected)
            accelerated_count += 1

        python_count = len(polygons) - accelerated_count
        backend = "mixed" if accelerated_count and python_count else "taichi" if accelerated_count else "python"
        diagnostic = (
            f"{fallback_count} polygon(s) used Python fallback"
            if fallback_count else ""
        )
        return ProjectionBatch(
            tuple(items),
            StageBackendStats(
                backend, accelerated_count, python_count, fallback_count, diagnostic,
                self.initialization_ns, self._first_use_ns,
                packed - packing_start, kernel_ns,
                perf_counter_ns() - reconstruction_start,
            ),
        )


class TaichiBroadPhaseBackend(_TaichiStageBackend):
    """Generate bounded sweep candidates with deterministic Python-compatible order."""

    def __init__(self, runtime: TaichiRuntime) -> None:
        super().__init__(runtime, "broad phase")

    def generate(self, entries: Sequence[ProjectedRenderEntry]) -> BroadPhaseResult:
        packing_start = perf_counter_ns()
        polygon_indices = tuple(_polygon_entry_indices(entries))
        bounds_by_index = _entry_screen_bounds(entries)
        work_count = len(polygon_indices)
        if work_count == 0:
            return BroadPhaseResult(
                (), 0,
                StageBackendStats("python", 0, 0, 0, self._diagnostic,
                                 self.initialization_ns, self._first_use_ns),
            )
        if not self.enabled:
            diagnostic = self._diagnostic or "Taichi broad phase backend is unavailable"
            self._diagnostic = diagnostic
            python_pairs, python_metrics, _ = _sweep_candidate_pairs(entries)
            return BroadPhaseResult(
                python_pairs, python_metrics.x_active_pair_count,
                StageBackendStats("python", 0, len(python_pairs), len(python_pairs), diagnostic,
                                 self.initialization_ns, self._first_use_ns),
            )
        if work_count > MAX_BROAD_PHASE_POLYGONS:
            diagnostic = (
                f"Taichi broad phase capacity exceeded ({work_count} polygons > "
                f"{MAX_BROAD_PHASE_POLYGONS}); complete batch recomputed in Python"
            )
            python_pairs, python_metrics, _ = _sweep_candidate_pairs(entries)
            return BroadPhaseResult(
                python_pairs, python_metrics.x_active_pair_count,
                StageBackendStats("python", 0, len(python_pairs), len(python_pairs), diagnostic,
                                 self.initialization_ns, self._first_use_ns),
            )
        possible_pairs = work_count * (work_count - 1) // 2
        if possible_pairs == 0:
            return BroadPhaseResult(
                (), 0,
                StageBackendStats("python", 0, 0, 0, "", self.initialization_ns, self._first_use_ns),
            )

        evaluator = self._evaluator
        np = evaluator.np
        bound_items = [bounds_by_index[index] for index in polygon_indices]
        bounds = np.array(
            [(item.min_x, item.min_y, item.max_x, item.max_y) for item in bound_items],
            dtype=np.float64,
        )
        accelerated_indices = {
            index for index in polygon_indices
            if entries[index].projection_accelerated
        }
        if _has_ambiguous_boundaries(
            bounds_by_index, polygon_indices, accelerated_indices,
        ):
            python_pairs, python_metrics, _ = _sweep_candidate_pairs(entries)
            diagnostic = "near-boundary numeric comparison; complete batch recomputed in Python"
            return BroadPhaseResult(
                python_pairs, python_metrics.x_active_pair_count,
                StageBackendStats(
                    "python", 0, len(python_pairs), len(python_pairs), diagnostic,
                    self.initialization_ns, self._first_use_ns,
                ),
            )
        # polygon_indices is ascending, so a stable sort on min_x keeps Python's
        # (min_x, entry index) tie order.
        min_x_values = [item.min_x for item in bound_items]
        sweep_order = np.asarray(
            sorted(range(work_count), key=min_x_values.__getitem__), dtype=np.int32,
        )
        capacity = min(possible_pairs, MAX_BROAD_PHASE_PAIRS)
        pairs = np.zeros((capacity, 2), dtype=np.int32)
        active = np.zeros(work_count, dtype=np.int32)
        result = np.zeros(3, dtype=np.int32)
        packed = perf_counter_ns()
        kernel_start = packed
        try:
            evaluator.sweep_candidate_batch(bounds, sweep_order, active, pairs, result)
            evaluator.ti.sync()
        except self._recognized_errors() as error:
            elapsed_ns = perf_counter_ns() - kernel_start
            self._disable(
                f"Taichi broad phase disabled after {type(error).__name__}: {error}; "
                "the incomplete batch was discarded and recomputed in Python"
            )
            python_pairs, python_metrics, _ = _sweep_candidate_pairs(entries)
            return BroadPhaseResult(
                python_pairs, python_metrics.x_active_pair_count,
                StageBackendStats("python", 0, len(python_pairs), len(python_pairs), self._diagnostic,
                                 self.initialization_ns, elapsed_ns,
                                 packed - packing_start, elapsed_ns, 0),
            )

        elapsed_ns = perf_counter_ns() - kernel_start
        if not self._first_use_ns:
            self._first_use_ns = perf_counter_ns() - packing_start
        reconstruction_start = perf_counter_ns()
        count, x_active_count, overflow = (int(value) for value in result)
        if overflow:
            diagnostic = (
                f"Taichi broad phase candidate capacity exceeded ({capacity:,}); "
                "complete batch recomputed in Python"
            )
            python_pairs, python_metrics, _ = _sweep_candidate_pairs(entries)
            return BroadPhaseResult(
                python_pairs, python_metrics.x_active_pair_count,
                StageBackendStats("python", 0, len(python_pairs), len(python_pairs), diagnostic,
                                 self.initialization_ns, self._first_use_ns),
            )
        accelerated_pairs = tuple(
            (polygon_indices[first], polygon_indices[second])
            for first, second in pairs[:count].tolist()
        )
        return BroadPhaseResult(
            accelerated_pairs, x_active_count,
            StageBackendStats(
                "taichi", count, 0, 0, "", self.initialization_ns, self._first_use_ns,
                packed - packing_start, elapsed_ns,
                perf_counter_ns() - reconstruction_start,
            ),
            bounds_by_index,
        )
