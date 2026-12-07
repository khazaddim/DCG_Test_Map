from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace
from functools import lru_cache
from math import isfinite
from typing import Iterable, Protocol, Sequence, TYPE_CHECKING

import dearcygui as dcg

from .math3d import (
    Camera3D, ProjectionPipeline, Vec2, Vec3, Viewport, clip_line_near, clip_line_to_viewport,
    shade_directional,
)
from .profiling import StageMeasurements
from .objects import _material_is_translucent
from .scene import (
    AnimatedImageMaterial,
    AnimationProjection,
    FrameContext,
    ImageMaterial,
    LineRenderLayer,
    OverlapDepthSorter,
    ProjectedRenderEntry,
    ray_plane_depth,
    RenderSorter,
    RenderStats,
    Scene3D,
    SolidMaterial,
    SortStats,
    StageBackendStats,
    WorldRenderPacket,
)

if TYPE_CHECKING:
    from Animation.ported_demos.taichi_stage_backend import ProjectedBatchItem, ProjectionBatch


class ProjectionBackend(Protocol):
    def project(
        self,
        polygons: Sequence[tuple[Vec3, ...]],
        frame: FrameContext,
        cull_normals: Sequence[Vec3 | None] | None = None,
    ) -> ProjectionBatch:
        ...


@dataclass
class PersistentOverlayState:
    transform: dcg.DrawingScale


@dataclass(frozen=True)
class PreparedDrawEntry:
    entry: ProjectedRenderEntry
    line_segments: tuple[tuple[Vec2, Vec2], ...] = ()


@dataclass(frozen=True)
class PipelineOutput:
    """Result of a full-pipeline backend: everything `emit_entries` needs, already ordered."""

    prepared: tuple[PreparedDrawEntry, ...]
    overlay_entries: tuple[ProjectedRenderEntry, ...]
    clipped_count: int
    projected_count: int
    cycle_detected: bool
    sort_stats: SortStats | None
    projection_stats: StageBackendStats
    # Entries carry only the edge segments they own, so these come from the backend.
    styled_edge_segments: int
    styled_edge_lines: int
    # Backend-reported time inside the call, by profiling stage, carved out of projection_clipping.
    stage_durations_ns: dict[str, int]


class PipelineBackend(Protocol):
    def run(
        self, renderer: CpuRenderer3D, packets: Sequence[WorldRenderPacket], frame: FrameContext,
    ) -> PipelineOutput | None:
        """Project, sort and occlude `packets`; return None when the configuration is unsupported."""
        ...


def clear_drawing_list(layer: dcg.DrawingList) -> None:
    for child in list(layer.children):
        child.delete_item()


@lru_cache(maxsize=256)
def _legacy_edge_material(color: object, thickness: float) -> SolidMaterial:
    return SolidMaterial(fill=None, outline=color, thickness=thickness, shaded=False, line_occluder=False)  # type: ignore[arg-type]


def _screen_lerp(p0: tuple[float, float], p1: tuple[float, float], amount: float) -> tuple[float, float]:
    return (
        p0[0] + (p1[0] - p0[0]) * amount,
        p0[1] + (p1[1] - p0[1]) * amount,
    )


def _bilinear_quad(
    points: tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...], tuple[float, ...]],
    u: float,
    v: float,
) -> tuple[float, ...]:
    weights = ((1.0 - u) * (1.0 - v), u * (1.0 - v), u * v, (1.0 - u) * v)
    return tuple(
        sum(point[coordinate] * weight for point, weight in zip(points, weights))
        for coordinate in range(len(points[0]))
    )


def _clip_image_cell_near(
    camera_points: Sequence[tuple[float, ...]],
    uv_points: Sequence[tuple[float, ...]],
    near_plane: float,
) -> list[tuple[Vec3, Vec2]]:
    vertices = [
        ((point[0], point[1], point[2]), (uv[0], uv[1]))
        for point, uv in zip(camera_points, uv_points)
    ]
    if all(point[2] >= near_plane for point, _uv in vertices):
        return vertices
    output: list[tuple[Vec3, Vec2]] = []
    previous, previous_uv = vertices[-1]
    for current, current_uv in vertices:
        if (current[2] >= near_plane) != (previous[2] >= near_plane):
            amount = (near_plane - previous[2]) / (current[2] - previous[2])
            intersection = (
                previous[0] + amount * (current[0] - previous[0]),
                previous[1] + amount * (current[1] - previous[1]),
                near_plane,
            )
            if not output or output[-1][0] != intersection:
                output.append((intersection, _screen_lerp(previous_uv, current_uv, amount)))
        if current[2] >= near_plane and (not output or output[-1][0] != current):
            output.append((current, current_uv))
        previous, previous_uv = current, current_uv
    if len(output) > 1 and output[0][0] == output[-1][0]:
        output.pop()
    return output


def _point_on_segment(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float], epsilon: float) -> bool:
    cross = (point[0] - start[0]) * (end[1] - start[1]) - (point[1] - start[1]) * (end[0] - start[0])
    if abs(cross) > epsilon:
        return False
    dot = ((point[0] - start[0]) * (end[0] - start[0])) + ((point[1] - start[1]) * (end[1] - start[1]))
    if dot < -epsilon:
        return False
    squared_length = ((end[0] - start[0]) ** 2) + ((end[1] - start[1]) ** 2)
    return dot <= squared_length + epsilon


def _point_in_polygon(point: tuple[float, float], polygon: tuple[tuple[float, float], ...], epsilon: float = 1e-6) -> bool:
    inside = False
    for index, start in enumerate(polygon):
        end = polygon[(index + 1) % len(polygon)]
        if _point_on_segment(point, start, end, epsilon):
            return True
        intersects = ((start[1] > point[1]) != (end[1] > point[1]))
        if not intersects:
            continue
        denominator = end[1] - start[1]
        if abs(denominator) <= epsilon:
            continue
        boundary_x = start[0] + (point[1] - start[1]) * (end[0] - start[0]) / denominator
        if boundary_x >= point[0] - epsilon:
            inside = not inside
    return inside


def _segment_intersection_parameter(
    line_start: tuple[float, float],
    line_end: tuple[float, float],
    edge_start: tuple[float, float],
    edge_end: tuple[float, float],
    epsilon: float = 1e-7,
) -> float | None:
    line_dx = line_end[0] - line_start[0]
    line_dy = line_end[1] - line_start[1]
    edge_dx = edge_end[0] - edge_start[0]
    edge_dy = edge_end[1] - edge_start[1]
    denominator = line_dx * edge_dy - line_dy * edge_dx
    if abs(denominator) <= epsilon:
        return None
    offset_x = edge_start[0] - line_start[0]
    offset_y = edge_start[1] - line_start[1]
    line_amount = (offset_x * edge_dy - offset_y * edge_dx) / denominator
    edge_amount = (offset_x * line_dy - offset_y * line_dx) / denominator
    if -epsilon <= line_amount <= 1.0 + epsilon and -epsilon <= edge_amount <= 1.0 + epsilon:
        return min(1.0, max(0.0, line_amount))
    return None


def _line_depth_at_screen_point(
    screen_point: tuple[float, float],
    camera_points: tuple[tuple[float, float, float], tuple[float, float, float]],
    frame: FrameContext,
) -> float | None:
    start, end = camera_points
    center_x, center_y = frame.viewport.center
    focal_length = frame.camera.focal_length(frame.viewport)
    normalized_x = (screen_point[0] - center_x) / focal_length
    normalized_y = (screen_point[1] - center_y) / focal_length
    delta_x = end[0] - start[0]
    delta_y = end[1] - start[1]
    delta_z = end[2] - start[2]
    candidates = []
    x_denominator = normalized_x * delta_z - delta_x
    if abs(x_denominator) > 1e-9:
        candidates.append((abs(x_denominator), (start[0] - normalized_x * start[2]) / x_denominator))
    y_denominator = normalized_y * delta_z - delta_y
    if abs(y_denominator) > 1e-9:
        candidates.append((abs(y_denominator), (start[1] - normalized_y * start[2]) / y_denominator))
    if not candidates:
        depth = 0.5 * (start[2] + end[2])
        return depth if depth >= frame.camera.near_plane else None
    amount = max(candidates, key=lambda item: item[0])[1]
    amount = min(1.0, max(0.0, amount))
    depth = start[2] + delta_z * amount
    return depth if depth >= frame.camera.near_plane else None


class CpuRenderer3D:
    def __init__(
        self, sorter: RenderSorter | None = None, *, reuse_camera_transforms: bool = True,
        projection_backend: ProjectionBackend | None = None,
        legacy_mesh_edges: bool = False,
        pipeline_backend: PipelineBackend | None = None,
    ) -> None:
        self.sorter = sorter or OverlapDepthSorter()
        self.reuse_camera_transforms = reuse_camera_transforms
        self.projection_backend = projection_backend
        # Replaces projection, sorting and line occlusion as one unit; the Python path is the fallback.
        self.pipeline_backend = pipeline_backend
        self.pipeline_fallback_reason = ""
        # Draw face-attached/styled mesh edges as standalone occluded world lines, for comparison.
        self.legacy_mesh_edges = legacy_mesh_edges
        self.last_projection_stats = StageBackendStats()
        self.last_styled_edge_segments = 0
        self.last_styled_edge_lines = 0
        self.depth_epsilon = 1e-5
        self._persistent_overlays: dict[object, PersistentOverlayState] = {}

    def render(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        scene: Scene3D,
        camera: Camera3D,
        viewport: Viewport,
        persistent_overlay_target: dcg.DrawingList | None = None,
        *,
        measurements: StageMeasurements | None = None,
    ) -> RenderStats:
        frame = FrameContext(camera=camera, viewport=viewport)
        if measurements is None:
            packets = self.collect_packets(scene, frame)
        else:
            packets = measurements.measure("scene_collection", self.collect_packets, scene, frame)
        if self.pipeline_backend is not None:
            piped = self._render_with_pipeline(
                context, target, scene, frame, packets, persistent_overlay_target, measurements,
            )
            if piped is not None:
                return piped
        if measurements is None:
            entries, clipped_count = self.project_packets(packets, frame)
        else:
            entries, clipped_count = measurements.measure("projection_clipping", self.project_packets, packets, frame)
        overlay_entries: list[ProjectedRenderEntry] = []
        background_entries: list[ProjectedRenderEntry] = []
        projected_entries: list[ProjectedRenderEntry] = []
        utility_line_entries: list[ProjectedRenderEntry] = []
        for entry in entries:
            if entry.kind == "stream":
                if entry.animation_projection is AnimationProjection.PERSISTENT_OVERLAY:
                    overlay_entries.append(entry)
                    continue
                if entry.animation_projection is AnimationProjection.PREPROJECTED_BACKGROUND:
                    background_entries.append(entry)
                    continue
            if entry.kind == "line" and entry.line_render_layer is LineRenderLayer.UTILITY:
                utility_line_entries.append(entry)
                continue
            projected_entries.append(entry)

        if measurements is None:
            sorted_result = self.sorter.sort(projected_entries, frame)
        elif isinstance(self.sorter, OverlapDepthSorter):
            sorted_result = self.sorter.sort(projected_entries, frame, measurements=measurements)
        else:
            sorted_result = measurements.measure("topological_ordering", self.sorter.sort, projected_entries, frame)
        underlay_entries = tuple(entry for entry in sorted_result.entries if self._is_utility_underlay(entry))
        primary_entries = tuple(entry for entry in sorted_result.entries if not self._is_utility_underlay(entry))
        polygon_entries = tuple(entry for entry in primary_entries if entry.kind == "polygon")
        emission_entries: list[ProjectedRenderEntry] = []
        for entry in underlay_entries:
            emission_entries.append(entry)
            emission_entries.extend(background_entries)
        emission_entries.extend(utility_line_entries)
        emission_entries.extend(primary_entries)
        if measurements is None:
            prepared = self.prepare_line_occlusion(emission_entries, polygon_entries, frame)
            emitted_count = self.emit_entries(
                context, target, scene, frame, prepared,
                persistent_overlay_target, overlay_entries,
            )
        else:
            prepared = measurements.measure("line_occlusion", self.prepare_line_occlusion, emission_entries, polygon_entries, frame)
            emitted_count = measurements.measure(
                "node_creation", self.emit_entries, context, target, scene, frame, prepared,
                persistent_overlay_target, overlay_entries,
            )

        return RenderStats(
            packet_count=len(packets),
            clipped_count=clipped_count,
            projected_count=len(projected_entries),
            emitted_count=emitted_count,
            cycle_detected=sorted_result.cycle_detected,
            sort_stats=sorted_result.sort_stats,
            reuse_camera_transforms=self.reuse_camera_transforms,
            projection_stats=self.last_projection_stats,
            styled_edge_segments=self.last_styled_edge_segments,
            styled_edge_lines=self.last_styled_edge_lines,
            legacy_mesh_edges=self.legacy_mesh_edges,
        )

    def _render_with_pipeline(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        scene: Scene3D,
        frame: FrameContext,
        packets: tuple[WorldRenderPacket, ...],
        persistent_overlay_target: dcg.DrawingList | None,
        measurements: StageMeasurements | None,
    ) -> RenderStats | None:
        """Render through `pipeline_backend`; None means this frame must use the Python path."""
        backend = self.pipeline_backend
        assert backend is not None

        def run() -> PipelineOutput | None:
            try:
                return backend.run(self, packets, frame)
            except Exception as error:  # A broken backend must not take rendering down with it.
                self.pipeline_fallback_reason = f"{type(error).__name__}: {error}"
                self.pipeline_backend = None
                return None

        if measurements is None:
            output = run()
        else:
            output = measurements.measure("projection_clipping", run)
            if output is not None:
                for stage, nanoseconds in output.stage_durations_ns.items():
                    measurements.reassign("projection_clipping", stage, nanoseconds)
        if output is None:
            return None
        if measurements is None:
            emitted_count = self.emit_entries(
                context, target, scene, frame, output.prepared,
                persistent_overlay_target, output.overlay_entries,
            )
        else:
            emitted_count = measurements.measure(
                "node_creation", self.emit_entries, context, target, scene, frame, output.prepared,
                persistent_overlay_target, output.overlay_entries,
            )
        self.last_projection_stats = output.projection_stats
        self.last_styled_edge_segments = output.styled_edge_segments
        self.last_styled_edge_lines = output.styled_edge_lines
        return RenderStats(
            packet_count=len(packets),
            clipped_count=output.clipped_count,
            projected_count=output.projected_count,
            emitted_count=emitted_count,
            cycle_detected=output.cycle_detected,
            sort_stats=output.sort_stats,
            reuse_camera_transforms=self.reuse_camera_transforms,
            projection_stats=output.projection_stats,
            styled_edge_segments=output.styled_edge_segments,
            styled_edge_lines=output.styled_edge_lines,
            legacy_mesh_edges=self.legacy_mesh_edges,
        )

    def collect_packets(self, scene: Scene3D, frame: FrameContext) -> tuple[WorldRenderPacket, ...]:
        collector = getattr(self.pipeline_backend, "collect_packets", None)
        if collector is not None and not self.legacy_mesh_edges:
            packets = collector(self, scene, frame)
        else:
            packets = tuple(self._collect_packets(scene, frame))
        if self.legacy_mesh_edges:
            return self._expand_legacy_mesh_edges(packets)
        return packets

    @staticmethod
    def _expand_legacy_mesh_edges(packets: Sequence[WorldRenderPacket]) -> tuple[WorldRenderPacket, ...]:
        """Replace face edges with standalone world lines, as MeshEdgeStyle accent edges used to be drawn."""
        expanded: list[WorldRenderPacket] = []
        emitted: set[object] = set()
        pending: list[WorldRenderPacket] = []
        pending_keys: frozenset[object] = frozenset()
        for packet in packets:
            keys = frozenset(edge[0] for edge in packet.face_edges)
            # A translucent face's reversed twin follows it with the same keys;
            # lines go after both, matching the old per-triangle emission order.
            if pending and keys != pending_keys:
                expanded.extend(pending)
                pending = []
            if not packet.face_edges:
                expanded.append(packet)
                continue
            expanded.append(replace(packet, face_edges=()))
            pending_keys = keys
            for key, slot_a, slot_b, style in packet.face_edges:
                if key in emitted:
                    continue
                emitted.add(key)
                pending.append(WorldRenderPacket(
                    kind="line",
                    points=(packet.points[slot_a], packet.points[slot_b]),
                    material=_legacy_edge_material(style.color, style.thickness),
                    line_render_layer=style.render_layer,
                    line_occluder=False,
                    source_id=packet.source_id,
                ))
        expanded.extend(pending)
        return tuple(expanded)

    def project_packets(
        self, packets: Iterable[WorldRenderPacket], frame: FrameContext,
    ) -> tuple[tuple[ProjectedRenderEntry, ...], int]:
        packets = tuple(packets)
        pipeline = ProjectionPipeline(frame.camera, frame.viewport)
        entries_by_index: list[ProjectedRenderEntry | None] = [None] * len(packets)
        accelerated_items = {}
        culled_indices: set[int] = set()
        batch_diagnostics = StageBackendStats()
        if self.projection_backend is not None:
            eligible_indices = tuple(
                index for index, packet in enumerate(packets)
                if packet.kind == "polygon"
                and not isinstance(packet.material, ImageMaterial)
                and not packet.billboard
                and not packet.image_clip_to_viewport
            )
            batch = self.projection_backend.project(
                tuple(packets[index].points for index in eligible_indices),
                frame,
                tuple(
                    packets[index].normal if packets[index].cull_back_face else None
                    for index in eligible_indices
                ),
            )
            for packet_index, item in zip(eligible_indices, batch.items):
                if item is None:
                    continue
                if item.culled:
                    culled_indices.add(packet_index)
                else:
                    accelerated_items[packet_index] = item
            batch_diagnostics = batch.diagnostics

        for stable_index, packet in enumerate(packets):
            if stable_index in culled_indices:
                continue
            entries_by_index[stable_index] = self._project_packet(
                packet, stable_index, frame, pipeline,
                accelerated_projection=accelerated_items.get(stable_index),
            )
        boundary_fallbacks = self._projection_boundary_fallbacks(
            entries_by_index, set(accelerated_items),
        )
        for stable_index in boundary_fallbacks:
            entries_by_index[stable_index] = self._project_packet(
                packets[stable_index], stable_index, frame, pipeline,
            )
        entries = tuple(entry for entry in entries_by_index if entry is not None)
        clipped_count = len(packets) - len(entries)
        if self.projection_backend is None:
            self.last_projection_stats = StageBackendStats(
                backend="python", python_count=len(packets),
                diagnostic=(
                    f"Julia pipeline disabled, using Python: {self.pipeline_fallback_reason}"
                    if self.pipeline_fallback_reason else ""
                ),
            )
        else:
            accelerated_count = (
                len(accelerated_items) + len(culled_indices) - len(boundary_fallbacks)
            )
            python_count = len(packets) - accelerated_count
            fallback_count = batch_diagnostics.fallback_count + len(boundary_fallbacks)
            diagnostic = batch_diagnostics.diagnostic
            if boundary_fallbacks:
                message = (
                    f"{len(boundary_fallbacks)} polygon(s) near numeric boundaries "
                    "were recomputed in Python to preserve downstream ordering"
                )
                diagnostic = f"{diagnostic}; {message}" if diagnostic else message
            self.last_projection_stats = StageBackendStats(
                backend=(
                    "mixed" if accelerated_count and python_count
                    else "taichi" if accelerated_count
                    else "python"
                ),
                accelerated_count=accelerated_count,
                python_count=python_count,
                fallback_count=fallback_count,
                diagnostic=diagnostic,
                initialization_ns=batch_diagnostics.initialization_ns,
                first_use_ns=batch_diagnostics.first_use_ns,
                packing_ns=batch_diagnostics.packing_ns,
                kernel_ns=batch_diagnostics.kernel_ns,
                reconstruction_ns=batch_diagnostics.reconstruction_ns,
            )
        return entries, clipped_count

    @staticmethod
    def _projection_boundary_fallbacks(
        entries: Sequence[ProjectedRenderEntry | None],
        accelerated_indices: set[int],
    ) -> set[int]:
        # Accelerated projection reproduces Python's operation order, so exact ties are
        # reproduced exactly. Only distinct-but-near bound values could flip a downstream
        # comparison if a backend rounded differently; recompute those in Python. Checking
        # every bound value per axis (not only active pairs) keeps this conservative and
        # O(n log n).
        if not accelerated_indices:
            return set()
        x_values: dict[float, list[int]] = {}
        y_values: dict[float, list[int]] = {}
        for index, entry in enumerate(entries):
            if entry is None or entry.kind != "polygon" or len(entry.points) < 3:
                continue
            xs, ys = zip(*entry.points)
            for value in (min(xs), max(xs)):
                x_values.setdefault(value, []).append(index)
            for value in (min(ys), max(ys)):
                y_values.setdefault(value, []).append(index)

        fallback: set[int] = set()
        for values in (x_values, y_values):
            ordered = sorted(values)
            for first, second in zip(ordered, ordered[1:]):
                tolerance = 1e-9 + 1e-10 * max(abs(first), abs(second))
                if second - first <= tolerance:
                    fallback.update(values[first])
                    fallback.update(values[second])
        return fallback & accelerated_indices

    def prepare_line_occlusion(
        self,
        entries: Iterable[ProjectedRenderEntry],
        polygon_entries: tuple[ProjectedRenderEntry, ...],
        frame: FrameContext,
    ) -> tuple[PreparedDrawEntry, ...]:
        prepared: list[PreparedDrawEntry] = []
        for entry in entries:
            segments = ()
            if entry.kind == "line":
                occluders = () if entry.line_render_layer is LineRenderLayer.UTILITY else polygon_entries
                segments = tuple(self._visible_line_segments(entry, occluders, frame))
            prepared.append(PreparedDrawEntry(entry, segments))
        return tuple(prepared)

    def emit_entries(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        scene: Scene3D,
        frame: FrameContext,
        prepared: Iterable[PreparedDrawEntry],
        persistent_overlay_target: dcg.DrawingList | None = None,
        overlay_entries: Iterable[ProjectedRenderEntry] = (),
    ) -> int:
        clear_drawing_list(target)
        dcg.DrawRect(
            context, parent=target, pmin=(0.0, 0.0),
            pmax=(frame.viewport.width, frame.viewport.height),
            fill=scene.background, color=0, thickness=-1,
        )
        prepared = tuple(prepared)
        # The last entry in draw order carrying an edge owns it, so no later
        # adjacent fill can cover half of its stroke and it is drawn only once.
        edge_owners: dict[object, int] = {}
        segment_count = 0
        for index, draw in enumerate(prepared):
            for segment in draw.entry.edge_segments:
                edge_owners[segment[0]] = index
            segment_count += len(draw.entry.edge_segments)
        line_count = 0
        emitted_count = 1
        for index, draw in enumerate(prepared):
            emitted_count += self._emit_entry(
                context, target, draw.entry, frame, (), line_segments=draw.line_segments,
            )
            for key, style, start, end in draw.entry.edge_segments:
                if edge_owners[key] != index:
                    continue
                dcg.DrawLine(
                    context, parent=target, p1=start, p2=end,
                    color=style.color, thickness=style.thickness,
                )
                line_count += 1
        emitted_count += line_count
        self.last_styled_edge_segments = segment_count
        self.last_styled_edge_lines = line_count
        if persistent_overlay_target is not None:
            self._sync_persistent_overlays(context, persistent_overlay_target, overlay_entries, frame)
        return emitted_count

    def _collect_packets(
        self,
        scene: Scene3D,
        frame: FrameContext,
    ) -> Iterable[WorldRenderPacket]:
        for item in scene.iter_visible():
            yield from item.collect(frame)

    def _project_packet(
        self,
        packet: WorldRenderPacket,
        stable_index: int,
        frame: FrameContext,
        pipeline: ProjectionPipeline,
        *,
        accelerated_projection: ProjectedBatchItem | None = None,
    ) -> ProjectedRenderEntry | None:
        if packet.kind == "stream":
            if packet.animation_projection is AnimationProjection.PERSISTENT_OVERLAY:
                if len(packet.points) != 1 or packet.world_size is None:
                    return None
                camera_point = frame.camera.world_to_camera(packet.points[0], frame.viewport)
                if camera_point[2] < frame.camera.near_plane:
                    return ProjectedRenderEntry(
                        kind="stream",
                        stable_index=stable_index,
                        average_depth=float("inf"),
                        points=(),
                        animation_projection=packet.animation_projection,
                        line_occluder=False,
                        stream_frame_count=packet.stream_frame_count,
                        stream_loop_seconds=packet.stream_loop_seconds,
                        stream_frame_builder=packet.stream_frame_builder,
                        cache_key=packet.cache_key,
                        visible=False,
                    )
                center = frame.camera.camera_to_screen(camera_point, frame.viewport)
                focal_length = frame.camera.focal_length(frame.viewport)
                scale_x = packet.world_size[0] * focal_length / camera_point[2]
                scale_y = packet.world_size[1] * focal_length / camera_point[2]
                visible = not (
                    center[0] + scale_x * 0.5 < 0.0
                    or center[0] - scale_x * 0.5 > frame.viewport.width
                    or center[1] + scale_y * 0.5 < 0.0
                    or center[1] - scale_y * 0.5 > frame.viewport.height
                )
                return ProjectedRenderEntry(
                    kind="stream",
                    stable_index=stable_index,
                    average_depth=camera_point[2],
                    points=(),
                    animation_projection=packet.animation_projection,
                    line_occluder=False,
                    stream_frame_count=packet.stream_frame_count,
                    stream_loop_seconds=packet.stream_loop_seconds,
                    stream_frame_builder=packet.stream_frame_builder,
                    cache_key=packet.cache_key,
                    overlay_origin=center,
                    overlay_scale=(scale_x, scale_y),
                    visible=visible,
                )
            if packet.animation_projection is AnimationProjection.PREPROJECTED_BACKGROUND:
                return ProjectedRenderEntry(
                    kind="stream",
                    stable_index=stable_index,
                    average_depth=0.0,
                    points=(),
                    animation_projection=packet.animation_projection,
                    line_occluder=False,
                    stream_frame_count=packet.stream_frame_count,
                    stream_loop_seconds=packet.stream_loop_seconds,
                    stream_frame_builder=packet.stream_frame_builder,
                    cache_key=packet.cache_key,
                )
            return None

        if packet.kind == "polygon":
            if (
                accelerated_projection is None
                and packet.cull_back_face
                and packet.normal is not None
                and not self._is_face_visible(packet, frame)
            ):
                return None
            image_material = packet.material if isinstance(packet.material, ImageMaterial) else None
            raw_camera_points = (
                accelerated_projection.camera_points
                if accelerated_projection is not None
                else tuple(
                    frame.camera.world_to_camera(point, frame.viewport)
                    for point in packet.points
                )
            )
            fully_in_front = not any(point[2] < frame.camera.near_plane for point in raw_camera_points)
            complete_quad = (
                (
                    pipeline._project_camera_complete_quad(raw_camera_points)
                    if self.reuse_camera_transforms
                    else pipeline.project_complete_quad(packet.points)
                )
                if image_material is not None and not packet.image_clip_to_viewport
                else None
            )
            projected = (
                accelerated_projection.projected
                if accelerated_projection is not None
                else (
                    pipeline._project_camera_polygon(raw_camera_points)
                    if self.reuse_camera_transforms
                    else pipeline.project_polygon(packet.points)
                )
            )
            if projected is None:
                return None
            image_points: tuple[tuple[float, float], ...] = ()
            if image_material is not None and complete_quad is not None:
                points = complete_quad.points
                average_depth = complete_quad.average_depth
                material = image_material
            elif image_material is not None and packet.image_clip_to_viewport and fully_in_front and len(raw_camera_points) == 4:
                points = projected.points
                average_depth = projected.average_depth
                material = image_material
                image_points = tuple(
                    frame.camera.camera_to_screen(point, frame.viewport)
                    for point in raw_camera_points
                )
            elif image_material is not None and len(raw_camera_points) == 4:
                points = projected.points
                average_depth = projected.average_depth
                material = image_material
            else:
                points = projected.points
                average_depth = projected.average_depth
                material = self._resolve_polygon_material(
                    replace(packet, material=image_material.fallback_material())
                    if image_material is not None
                    else packet,
                    frame,
                )
            horizontal_plane = None
            if (
                isinstance(self.sorter, OverlapDepthSorter)
                and self.sorter.use_coplanar_edge_filter
                and packet.points
                and isfinite(packet.points[0][2])
                and all(point[2] == packet.points[0][2] for point in packet.points)
            ):
                horizontal_plane = packet.points[0][2]
            return ProjectedRenderEntry(
                kind="polygon",
                stable_index=stable_index,
                average_depth=average_depth,
                points=points,
                camera_points=(
                    raw_camera_points
                    if self.reuse_camera_transforms or fully_in_front
                    else tuple(frame.camera.world_to_camera(point, frame.viewport) for point in packet.points)
                ),
                material=material,
                animation_projection=packet.animation_projection,
                line_render_layer=packet.line_render_layer,
                line_occluder=self._resolve_line_occluder(packet, material),
                image_points=image_points,
                image_clip_to_viewport=packet.image_clip_to_viewport or (
                    isinstance(material, ImageMaterial) and complete_quad is None
                ),
                cache_key=packet.cache_key,
                billboard=packet.billboard,
                source_id=packet.source_id,
                horizontal_plane=horizontal_plane,
                projection_accelerated=accelerated_projection is not None,
                edge_segments=(
                    self._project_face_edges(packet.face_edges, raw_camera_points, frame)
                    if packet.face_edges else ()
                ),
            )

        if packet.kind == "line":
            if len(packet.points) != 2:
                return None
            projected = pipeline.project_line(packet.points[0], packet.points[1])
            if projected is None:
                return None
            return ProjectedRenderEntry(
                kind="line",
                stable_index=stable_index,
                average_depth=projected.average_depth,
                points=(projected.p0, projected.p1),
                camera_points=projected.camera_points,
                material=packet.material,
                line_render_layer=packet.line_render_layer,
                line_occluder=False,
                source_id=packet.source_id,
            )

        if packet.kind == "text":
            if len(packet.points) != 1:
                return None
            camera_point = frame.camera.world_to_camera(packet.points[0], frame.viewport)
            if camera_point[2] < frame.camera.near_plane:
                return None
            screen = frame.camera.camera_to_screen(camera_point, frame.viewport)
            if not frame.viewport.contains(screen):
                return None
            apparent_scale = frame.camera.focal_length(frame.viewport) / camera_point[2]
            text_size = max(
                packet.text_min_size,
                min(packet.text_max_size, packet.text_size * apparent_scale),
            )
            return ProjectedRenderEntry(
                kind="text",
                stable_index=stable_index,
                average_depth=camera_point[2],
                points=(screen,),
                line_render_layer=packet.line_render_layer,
                line_occluder=False,
                text=packet.text,
                text_size=text_size,
                text_color=packet.text_color,
            )

        return None

    def _project_face_edges(
        self,
        face_edges: tuple[tuple[object, int, int, object], ...],
        camera_points: Sequence[Vec3],
        frame: FrameContext,
    ) -> tuple[tuple[object, object, Vec2, Vec2], ...]:
        # Project the face's original edges, not the clipped polygon outline, so
        # near-plane and viewport cuts never get a line.
        camera = frame.camera
        viewport = frame.viewport
        near_plane = camera.near_plane
        segments = []
        for key, slot_a, slot_b, style in face_edges:
            clipped_camera = clip_line_near(camera_points[slot_a], camera_points[slot_b], near_plane)
            if clipped_camera is None:
                continue
            clipped_screen = clip_line_to_viewport(
                camera.camera_to_screen(clipped_camera[0], viewport),
                camera.camera_to_screen(clipped_camera[1], viewport),
                viewport,
            )
            if clipped_screen is None:
                continue
            segments.append((key, style, clipped_screen[0], clipped_screen[1]))
        return tuple(segments)

    def _is_face_visible(self, packet: WorldRenderPacket, frame: FrameContext) -> bool:
        if packet.normal is None or not packet.points:
            return True
        count = float(len(packet.points))
        center = (
            sum(point[0] for point in packet.points) / count,
            sum(point[1] for point in packet.points) / count,
            sum(point[2] for point in packet.points) / count,
        )
        eye_vector = (
            frame.eye[0] - center[0],
            frame.eye[1] - center[1],
            frame.eye[2] - center[2],
        )
        return (
            packet.normal[0] * eye_vector[0]
            + packet.normal[1] * eye_vector[1]
            + packet.normal[2] * eye_vector[2]
        ) > 1e-6

    def _resolve_polygon_material(
        self,
        packet: WorldRenderPacket,
        frame: FrameContext,
    ) -> SolidMaterial | None:
        if packet.material is None:
            return None
        material = packet.material
        if (
            isinstance(material, SolidMaterial)
            and material.fill is not None
            and material.shaded
            and packet.normal is not None
            and isinstance(material.fill, tuple)
        ):
            return replace(
                material,
                fill=shade_directional(material.fill, packet.normal, frame.light_direction),
            )
        if isinstance(material, SolidMaterial):
            return material
        return SolidMaterial(
            fill=material.fill,
            outline=material.outline,
            thickness=material.thickness,
            shaded=material.shaded,
            blend_mode=material.blend_mode,
            line_occluder=material.line_occluder,
        )

    def _resolve_line_occluder(
        self,
        packet: WorldRenderPacket,
        material: SolidMaterial | None,
    ) -> bool:
        if packet.line_occluder is not None:
            return packet.line_occluder
        if material is not None:
            return material.line_occluder
        return packet.kind == "polygon"

    def _is_utility_underlay(self, entry: ProjectedRenderEntry) -> bool:
        return (
            entry.kind == "polygon"
            and not entry.billboard
            and not entry.line_occluder
            and (entry.material is None or not _material_is_translucent(entry.material))
        )

    def _emit_entry(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entry: ProjectedRenderEntry,
        frame: FrameContext,
        polygon_entries: tuple[ProjectedRenderEntry, ...],
        *,
        line_segments: tuple[tuple[Vec2, Vec2], ...] | None = None,
    ) -> int:
        if entry.kind == "polygon":
            if isinstance(entry.material, AnimatedImageMaterial):
                return self._emit_animated_image(context, target, entry, frame)
            if isinstance(entry.material, ImageMaterial):
                return self._emit_image(context, target, entry, frame, entry.material.texture)
            fill = entry.material.fill if entry.material is not None else None
            outline = entry.material.outline if entry.material is not None else 0
            thickness = entry.material.thickness if entry.material is not None else -1
            emitted = 0
            if fill is not None and len(entry.points) == 3:
                dcg.DrawTriangle(
                    context,
                    parent=target,
                    p1=entry.points[0],
                    p2=entry.points[1],
                    p3=entry.points[2],
                    fill=fill,
                    color=0,
                    thickness=thickness,
                )
                emitted += 1
            elif fill is not None and len(entry.points) == 4:
                dcg.DrawQuad(
                    context,
                    parent=target,
                    p1=entry.points[0],
                    p2=entry.points[1],
                    p3=entry.points[2],
                    p4=entry.points[3],
                    fill=fill,
                    color=0,
                    thickness=thickness,
                )
                emitted += 1
            elif fill is not None:
                dcg.DrawPolygon(
                    context,
                    parent=target,
                    points=entry.points,
                    fill=fill,
                    color=0,
                    thickness=thickness,
                )
                emitted += 1
            if outline is not None and outline != 0:
                for index, start in enumerate(entry.points):
                    dcg.DrawLine(
                        context,
                        parent=target,
                        p1=start,
                        p2=entry.points[(index + 1) % len(entry.points)],
                        color=outline,
                        thickness=thickness,
                    )
                    emitted += 1
            return emitted

        if entry.kind == "stream":
            return self._emit_stream(context, target, entry, frame)

        if entry.kind == "line":
            color = 0
            thickness = -1
            if entry.material is not None:
                if entry.material.outline is not None:
                    color = entry.material.outline
                elif entry.material.fill is not None:
                    color = entry.material.fill
                thickness = entry.material.thickness
            visible_segments = (
                self._visible_line_segments(entry, polygon_entries, frame)
                if line_segments is None else line_segments
            )
            for start, end in visible_segments:
                dcg.DrawLine(
                    context,
                    parent=target,
                    p1=start,
                    p2=end,
                    color=color,
                    thickness=thickness,
                )
            return len(visible_segments)

        if entry.kind == "text":
            dcg.DrawText(
                context,
                parent=target,
                pos=entry.points[0],
                text=entry.text,
                size=-entry.text_size,
                color=entry.text_color,
            )
            return 1

        return 0

    def _emit_animated_image(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entry: ProjectedRenderEntry,
        frame: FrameContext,
    ) -> int:
        material = entry.material
        assert isinstance(material, AnimatedImageMaterial)
        stream_parent = self._stream_parent(context, target, entry, frame)
        stream = dcg.utils.DrawStream(context, parent=stream_parent)
        stream.time_modulus = material.loop_seconds
        for frame_index in range(len(material.frames)):
            with dcg.DrawingList(context) as drawing:
                self._emit_image(
                    context,
                    drawing,
                    entry,
                    frame,
                    material.frame_texture(frame_index),
                )
            stream.push(drawing, material.frame_end_time(frame_index))
        return 1

    def _emit_stream(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entry: ProjectedRenderEntry,
        frame: FrameContext,
    ) -> int:
        builder = entry.stream_frame_builder
        if builder is None or entry.stream_frame_count < 1 or entry.stream_loop_seconds <= 0.0:
            return 0
        stream = dcg.utils.DrawStream(context, parent=target)
        stream.time_modulus = entry.stream_loop_seconds
        frame_duration = entry.stream_loop_seconds / entry.stream_frame_count
        for frame_index in range(entry.stream_frame_count):
            with dcg.DrawingList(context) as drawing:
                builder(context, drawing, frame, frame_index)
            stream.push(drawing, (frame_index + 1) * frame_duration)
        return 1

    def _emit_image(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entry: ProjectedRenderEntry,
        frame: FrameContext,
        texture: object,
    ) -> int:
        if entry.image_clip_to_viewport and len(entry.image_points) == 4:
            parent = self._stream_parent(context, target, entry, frame)
            return self._emit_quad_image(context, parent, entry, texture)
        return self._emit_tessellated_image(context, target, entry, frame, texture)

    def _emit_tessellated_image(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entry: ProjectedRenderEntry,
        frame: FrameContext,
        texture: object,
    ) -> int:
        material = entry.material
        assert isinstance(material, ImageMaterial)
        if len(entry.camera_points) != 4:
            return 0
        parent = self._stream_parent(context, target, entry, frame)
        emitted = 0
        for row in range(material.tessellation):
            v0 = row / material.tessellation
            v1 = (row + 1) / material.tessellation
            for column in range(material.tessellation):
                u0 = column / material.tessellation
                u1 = (column + 1) / material.tessellation
                camera_points = tuple(
                    _bilinear_quad(entry.camera_points, u, v)
                    for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
                )
                uv_points = tuple(
                    _bilinear_quad(material.uv_coordinates, u, v)
                    for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
                )
                vertices = _clip_image_cell_near(camera_points, uv_points, frame.camera.near_plane)
                if len(vertices) < 3:
                    continue
                screen_points = [
                    frame.camera.camera_to_screen(point, frame.viewport) for point, _uv in vertices
                ]
                indices = (
                    [(0, 1, 2, 3)] if len(vertices) == 4
                    else [(0, index, index + 1, index + 1) for index in range(1, len(vertices) - 1)]
                )
                for a, b, c, d in indices:
                    # DrawImage accepts four corners; repeat the last for clipped triangles.
                    dcg.DrawImage(
                        context,
                        parent=parent,
                        texture=texture,
                        p1=screen_points[a],
                        p2=screen_points[b],
                        p3=screen_points[c],
                        p4=screen_points[d],
                        uv1=vertices[a][1],
                        uv2=vertices[b][1],
                        uv3=vertices[c][1],
                        uv4=vertices[d][1],
                    )
                    emitted += 1
        return emitted

    def _emit_quad_image(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entry: ProjectedRenderEntry,
        texture: object,
    ) -> int:
        material = entry.material
        assert isinstance(material, ImageMaterial)
        dcg.DrawImage(
            context,
            parent=target,
            texture=texture,
            p1=entry.image_points[0],
            p2=entry.image_points[1],
            p3=entry.image_points[2],
            p4=entry.image_points[3],
            uv1=material.uv_coordinates[0],
            uv2=material.uv_coordinates[1],
            uv3=material.uv_coordinates[2],
            uv4=material.uv_coordinates[3],
        )
        return 1

    def _stream_parent(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entry: ProjectedRenderEntry,
        frame: FrameContext,
    ) -> dcg.DrawingList:
        if not entry.image_clip_to_viewport:
            return target
        return dcg.DrawingClip(
            context,
            parent=target,
            pmin=(0.0, 0.0),
            pmax=(frame.viewport.width, frame.viewport.height),
            clip_rendering=True,
        )

    def _overlay_key(self, entry: ProjectedRenderEntry) -> object:
        cache_key = entry.cache_key
        if cache_key is None:
            return ("stable", entry.stable_index)
        try:
            hash(cache_key)
        except TypeError:
            return (type(cache_key), id(cache_key))
        return cache_key

    def _sync_persistent_overlays(
        self,
        context: dcg.Context,
        target: dcg.DrawingList,
        entries: Iterable[ProjectedRenderEntry],
        frame: FrameContext,
    ) -> None:
        seen_keys: set[object] = set()
        for entry in entries:
            key = self._overlay_key(entry)
            seen_keys.add(key)
            state = self._persistent_overlays.get(key)
            if state is None:
                transform = dcg.DrawingScale(context, parent=target, show=False)
                builder = entry.stream_frame_builder
                if builder is not None and entry.stream_frame_count > 0 and entry.stream_loop_seconds > 0.0:
                    stream = dcg.utils.DrawStream(context, parent=transform)
                    stream.time_modulus = entry.stream_loop_seconds
                    frame_duration = entry.stream_loop_seconds / entry.stream_frame_count
                    for frame_index in range(entry.stream_frame_count):
                        with dcg.DrawingList(context) as drawing:
                            builder(context, drawing, frame, frame_index)
                        stream.push(drawing, (frame_index + 1) * frame_duration)
                state = PersistentOverlayState(transform=transform)
                self._persistent_overlays[key] = state
            state.transform.show = entry.visible
            if entry.visible and entry.overlay_origin is not None:
                state.transform.origin = entry.overlay_origin
                state.transform.scales = entry.overlay_scale
        for key in list(self._persistent_overlays):
            if key in seen_keys:
                continue
            self._persistent_overlays[key].transform.delete_item()
            del self._persistent_overlays[key]

    def _visible_line_segments(
        self,
        entry: ProjectedRenderEntry,
        polygon_entries: tuple[ProjectedRenderEntry, ...],
        frame: FrameContext,
    ) -> list[tuple[tuple[float, float], tuple[float, float]]]:
        if len(entry.points) != 2 or len(entry.camera_points) != 2:
            return []

        parameters = [0.0, 1.0]
        line_start, line_end = entry.points
        line_bounds = (
            min(line_start[0], line_end[0]),
            min(line_start[1], line_end[1]),
            max(line_start[0], line_end[0]),
            max(line_start[1], line_end[1]),
        )
        candidate_polygons: list[ProjectedRenderEntry] = []
        for polygon in polygon_entries:
            if polygon is entry or len(polygon.points) < 3 or not polygon.line_occluder:
                continue
            polygon_bounds = (
                min(point[0] for point in polygon.points),
                min(point[1] for point in polygon.points),
                max(point[0] for point in polygon.points),
                max(point[1] for point in polygon.points),
            )
            if (
                line_bounds[2] < polygon_bounds[0]
                or line_bounds[0] > polygon_bounds[2]
                or line_bounds[3] < polygon_bounds[1]
                or line_bounds[1] > polygon_bounds[3]
            ):
                continue
            candidate_polygons.append(polygon)
            for index, edge_start in enumerate(polygon.points):
                edge_end = polygon.points[(index + 1) % len(polygon.points)]
                parameter = _segment_intersection_parameter(line_start, line_end, edge_start, edge_end)
                if parameter is not None:
                    parameters.append(parameter)

        if not candidate_polygons:
            return [(line_start, line_end)]

        parameters = sorted(parameters)
        unique_parameters: list[float] = []
        for parameter in parameters:
            if not unique_parameters or abs(parameter - unique_parameters[-1]) > 1e-6:
                unique_parameters.append(parameter)

        visible_segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
        for start_amount, end_amount in zip(unique_parameters, unique_parameters[1:]):
            if end_amount - start_amount <= 1e-6:
                continue
            midpoint = _screen_lerp(line_start, line_end, 0.5 * (start_amount + end_amount))
            line_depth = _line_depth_at_screen_point(midpoint, entry.camera_points, frame)
            if line_depth is None:
                continue
            occluded = False
            for polygon in candidate_polygons:
                if not _point_in_polygon(midpoint, polygon.points):
                    continue
                polygon_depth = ray_plane_depth(midpoint, polygon.camera_points, frame)
                if polygon_depth is None:
                    continue
                if line_depth > polygon_depth + self.depth_epsilon:
                    occluded = True
                    break
            if occluded:
                continue
            visible_segments.append(
                (
                    _screen_lerp(line_start, line_end, start_amount),
                    _screen_lerp(line_start, line_end, end_amount),
                )
            )
        return visible_segments
