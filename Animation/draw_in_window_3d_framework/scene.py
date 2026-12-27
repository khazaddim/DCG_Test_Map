from __future__ import annotations

import copy
from dataclasses import dataclass, field
from enum import Enum
import heapq
from time import perf_counter
from typing import Any, Callable, Iterable, Literal, Protocol, Sequence, TypeAlias, runtime_checkable
import weakref

from .math3d import DEFAULT_LIGHT_DIRECTION, Camera3D, Color, Vec2, Vec3, Viewport, cross, dot, subtract
from .profiling import StageMeasurements


ColorValue: TypeAlias = Color | int
PacketKind: TypeAlias = Literal["polygon", "line", "text", "stream"]
StreamFrameBuilder: TypeAlias = Callable[[Any, Any, "FrameContext", int], None]


class AnimationProjection(Enum):
    PERSISTENT_OVERLAY = "persistent_overlay"
    PREPROJECTED_BACKGROUND = "preprojected_background"
    OCCLUDABLE_WORLD = "occludable_world"


class LineRenderLayer(Enum):
    WORLD = "world"
    UTILITY = "utility"


class BillboardFacing(Enum):
    CAMERA_YAW = "camera_yaw"


class FieldAssociation(Enum):
    CELL = "cell"
    NODE = "node"


class OutOfRangePolicy(Enum):
    CLAMP = "clamp"
    TRANSPARENT = "transparent"


@dataclass(frozen=True)
class FrameContext:
    camera: Camera3D
    viewport: Viewport
    light_direction: Vec3 = DEFAULT_LIGHT_DIRECTION
    eye: Vec3 = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "eye", self.camera.eye(self.viewport))


@runtime_checkable
class Material3D(Protocol):
    fill: ColorValue | None
    outline: ColorValue | None
    thickness: float
    shaded: bool
    blend_mode: str | None
    line_occluder: bool


@dataclass(frozen=True)
class SolidMaterial:
    """Flat or shaded fill/outline material used by retained solid world primitives."""

    fill: ColorValue | None
    outline: ColorValue | None = (24, 27, 25)
    thickness: float = -2.0
    shaded: bool = True
    blend_mode: str | None = None
    line_occluder: bool = True


ColorMap: TypeAlias = Callable[[float], ColorValue]


def grayscale_color_map(amount: float) -> Color:
    channel = int(round(max(0.0, min(1.0, amount)) * 255.0))
    return channel, channel, channel


def turbo_color_map(amount: float) -> Color:
    amount = max(0.0, min(1.0, amount))
    red = int(round(34.0 + 221.0 * min(1.0, max(0.0, amount * 1.7))))
    green = int(round(48.0 + 207.0 * (1.0 - abs(amount - 0.5) * 2.0)))
    blue = int(round(180.0 * max(0.0, 1.0 - amount * 1.25)))
    return red, green, blue


@dataclass(frozen=True)
class ScalarFieldMaterial:
    values: tuple[float, ...]
    association: FieldAssociation = FieldAssociation.CELL
    color_map: ColorMap = turbo_color_map
    value_range: tuple[float, float] | None = None
    out_of_range: OutOfRangePolicy = OutOfRangePolicy.CLAMP
    outline: ColorValue | None = None
    thickness: float = -1.0
    shaded: bool = True
    blend_mode: str | None = None
    line_occluder: bool = True
    fill: ColorValue | None = None

    def color_for_value(self, value: float) -> ColorValue | None:
        value_min, value_max = self.resolved_range()
        if value_max <= value_min:
            amount = 0.0
        else:
            amount = (value - value_min) / (value_max - value_min)
        if amount < 0.0 or amount > 1.0:
            if self.out_of_range is OutOfRangePolicy.TRANSPARENT:
                return None
            amount = max(0.0, min(1.0, amount))
        return self.color_map(amount)

    def resolved_range(self) -> tuple[float, float]:
        if self.value_range is not None:
            return self.value_range
        if not self.values:
            return 0.0, 1.0
        return min(self.values), max(self.values)


@dataclass(frozen=True)
class ImageMaterial:
    """Single texture material for billboard quads or selected box faces."""

    texture: object
    uv_coordinates: tuple[Vec2, Vec2, Vec2, Vec2] = (
        (0.0, 0.0),
        (1.0, 0.0),
        (1.0, 1.0),
        (0.0, 1.0),
    )
    tessellation: int = 12
    fill: ColorValue | None = (160, 160, 160)
    outline: ColorValue | None = (24, 27, 25)
    thickness: float = -2.0
    shaded: bool = True
    blend_mode: str | None = None
    line_occluder: bool = True

    def __post_init__(self) -> None:
        if self.tessellation < 1:
            raise ValueError("tessellation must be at least 1")

    def fallback_material(self) -> SolidMaterial:
        return SolidMaterial(
            fill=self.fill,
            outline=self.outline,
            thickness=self.thickness,
            shaded=self.shaded,
            blend_mode=self.blend_mode,
            line_occluder=self.line_occluder,
        )


@dataclass(frozen=True)
class AnimatedImageMaterial(ImageMaterial):
    """Frame-cycled texture material for billboards and other image-backed packets."""

    texture: object | None = None
    frames: tuple[object, ...] = ()
    loop_seconds: float = 1.0
    frame_offset: int = 0
    projection_policy: AnimationProjection = AnimationProjection.OCCLUDABLE_WORLD

    def __post_init__(self) -> None:
        if not self.frames:
            raise ValueError("frames must contain at least one texture")
        if self.texture is None:
            object.__setattr__(self, "texture", self.frames[0])
        super().__post_init__()
        if self.loop_seconds <= 0.0:
            raise ValueError("loop_seconds must be positive")

    def frame_texture(self, frame_index: int) -> object:
        return self.frames[(frame_index + self.frame_offset) % len(self.frames)]

    def frame_end_time(self, frame_index: int) -> float:
        return (frame_index + 1) * self.loop_seconds / len(self.frames)


@dataclass(frozen=True)
class WorldRenderPacket:
    kind: PacketKind
    points: tuple[Vec3, ...]
    material: Material3D | None = None
    animation_projection: AnimationProjection | None = None
    line_render_layer: LineRenderLayer = LineRenderLayer.WORLD
    line_occluder: bool | None = None
    normal: Vec3 | None = None
    cull_back_face: bool = False
    image_clip_to_viewport: bool = False
    text: str = ""
    text_size: float = 0.0
    text_min_size: float = 0.0
    text_max_size: float = float("inf")
    text_color: ColorValue = (255, 255, 255)
    stream_frame_count: int = 0
    stream_loop_seconds: float = 0.0
    stream_frame_builder: StreamFrameBuilder | None = None
    cache_key: object | None = None
    world_size: tuple[float, float] | None = None
    billboard: bool = False
    source_id: int | None = None
    # (edge_key, vertex_slot_a, vertex_slot_b, MeshEdgeStyle) drawn attached to this face.
    face_edges: tuple[tuple[object, int, int, object], ...] = ()


@dataclass(frozen=True)
class ProjectedRenderEntry:
    kind: PacketKind
    stable_index: int
    average_depth: float
    points: tuple[Vec2, ...]
    camera_points: tuple[Vec3, ...] = ()
    material: Material3D | None = None
    animation_projection: AnimationProjection | None = None
    line_render_layer: LineRenderLayer = LineRenderLayer.WORLD
    line_occluder: bool = True
    image_points: tuple[Vec2, ...] = ()
    image_clip_to_viewport: bool = False
    text: str = ""
    text_size: float = 0.0
    text_color: ColorValue = (255, 255, 255)
    stream_frame_count: int = 0
    stream_loop_seconds: float = 0.0
    stream_frame_builder: StreamFrameBuilder | None = None
    cache_key: object | None = None
    overlay_origin: Vec2 | None = None
    overlay_scale: tuple[float, float] = (1.0, 1.0)
    visible: bool = True
    billboard: bool = False
    source_id: int | None = None
    horizontal_plane: float | None = None
    projection_accelerated: bool = False
    # (edge_key, MeshEdgeStyle, screen_start, screen_end), already clipped.
    edge_segments: tuple[tuple[object, object, Vec2, Vec2], ...] = ()


@dataclass(frozen=True)
class ObjectHandle:
    object_id: int


@runtime_checkable
class Renderable3D(Protocol):
    visible: bool

    def collect(self, frame: FrameContext) -> Iterable[WorldRenderPacket]:
        ...


class TrackedSceneObject:
    """Notify containing scenes when a public object field is assigned."""

    def __copy__(self) -> TrackedSceneObject:
        result = type(self).__new__(type(self))
        result.__dict__.update((name, value) for name, value in self.__dict__.items() if name != "_scene_refs")
        return result

    def __deepcopy__(self, memo: dict[int, object]) -> TrackedSceneObject:
        result = type(self).__new__(type(self))
        memo[id(self)] = result
        result.__dict__.update(
            (name, copy.deepcopy(value, memo))
            for name, value in self.__dict__.items() if name != "_scene_refs"
        )
        return result

    def __setattr__(self, name: str, value: object) -> None:
        object.__setattr__(self, name, value)
        if not name.startswith("_"):
            self._notify_scenes()

    def __delattr__(self, name: str) -> None:
        object.__delattr__(self, name)
        if not name.startswith("_"):
            self._notify_scenes()

    def _notify_scenes(self) -> None:
        for scene_ref in self.__dict__.get("_scene_refs", ()):
            scene = scene_ref()
            if scene is not None:
                scene._object_changed(self)

    def _attach_scene(self, scene: Scene3D) -> None:
        refs = self.__dict__.setdefault("_scene_refs", [])
        refs[:] = [ref for ref in refs if ref() is not None]
        if not any(ref() is scene for ref in refs):
            refs.append(weakref.ref(scene))

    def _detach_scene(self, scene: Scene3D) -> None:
        refs = self.__dict__.get("_scene_refs", [])
        refs[:] = [ref for ref in refs if ref() is not None and ref() is not scene]


@dataclass
class Scene3D:
    """Retained container of visible 3D objects composed into one world scene."""

    background: ColorValue = (19, 24, 31)
    _objects: dict[int, Renderable3D] = field(default_factory=dict, init=False, repr=False)
    _next_object_id: int = field(default=1, init=False, repr=False)
    _tracked_counts: dict[int, int] = field(default_factory=dict, init=False, repr=False, compare=False)
    _shared_membership: list[bool] = field(default_factory=lambda: [False], init=False, repr=False, compare=False)
    structure_revision: int = field(default=0, init=False, compare=False)
    object_revision: int = field(default=0, init=False, compare=False)

    def __copy__(self) -> Scene3D:
        result = type(self).__new__(type(self))
        result.__dict__.update(self.__dict__)
        result.__dict__["_change_listeners"] = []
        self._shared_membership[0] = True
        self._notify_change(None)
        return result

    def __deepcopy__(self, memo: dict[int, object]) -> Scene3D:
        result = type(self).__new__(type(self))
        memo[id(self)] = result
        result.__dict__.update(
            (name, copy.deepcopy(value, memo)) for name, value in self.__dict__.items()
            if name not in {"_tracked_counts", "_change_listeners", "_shared_membership"}
        )
        result._tracked_counts = {}
        result.__dict__["_change_listeners"] = []
        result._shared_membership = [False]
        for item in result._objects.values():
            if isinstance(item, TrackedSceneObject):
                key = id(item)
                if key not in result._tracked_counts:
                    item._attach_scene(result)
                result._tracked_counts[key] = result._tracked_counts.get(key, 0) + 1
        return result

    @property
    def _change_listeners(self) -> list[weakref.WeakMethod]:
        return self.__dict__.setdefault("_change_listeners", [])

    def _subscribe_changes(self, listener: Callable[[Renderable3D | None], None]) -> None:
        self._change_listeners.append(weakref.WeakMethod(listener))

    def _unsubscribe_changes(self, listener: Callable[[Renderable3D | None], None]) -> None:
        self._change_listeners[:] = [
            ref for ref in self._change_listeners if ref() is not None and ref() != listener
        ]

    def _notify_change(self, item: Renderable3D | None) -> None:
        live = []
        for ref in self._change_listeners:
            listener = ref()
            if listener is not None:
                live.append(ref)
                listener(item)
        self._change_listeners[:] = live

    def _object_changed(self, item: Renderable3D) -> None:
        self.object_revision += 1
        self._notify_change(item)

    def add(self, item: Renderable3D) -> ObjectHandle:
        handle = ObjectHandle(self._next_object_id)
        self._objects[handle.object_id] = item
        self._next_object_id += 1
        if isinstance(item, TrackedSceneObject):
            key = id(item)
            if key not in self._tracked_counts:
                item._attach_scene(self)
            self._tracked_counts[key] = self._tracked_counts.get(key, 0) + 1
        self.structure_revision += 1
        self._notify_change(None)
        return handle

    def get(self, handle: ObjectHandle) -> Renderable3D:
        return self._objects[handle.object_id]

    def remove(self, handle: ObjectHandle) -> None:
        item = self._objects.pop(handle.object_id)
        if isinstance(item, TrackedSceneObject):
            key = id(item)
            self._tracked_counts[key] -= 1
            if self._tracked_counts[key] == 0:
                del self._tracked_counts[key]
                item._detach_scene(self)
        self.structure_revision += 1
        self._notify_change(None)

    def update_object(self, handle: ObjectHandle, **changes: object) -> None:
        item = self.get(handle)
        updater = getattr(item, "update_object", None)
        if updater is None:
            for name, value in changes.items():
                if not hasattr(item, name):
                    raise AttributeError(f"{type(item).__name__} has no field {name!r}")
                setattr(item, name, value)
            return
        updater(**changes)

    def iter_visible(self) -> Iterable[Renderable3D]:
        for item in self._objects.values():
            if item.visible:
                yield item

    def iter_objects(self) -> Iterable[Renderable3D]:
        return iter(self._objects.values())

    @property
    def object_count(self) -> int:
        return len(self._objects)


@dataclass(frozen=True)
class SortResult:
    entries: tuple[ProjectedRenderEntry, ...]
    cycle_detected: bool = False
    sort_stats: SortStats | None = None


@dataclass(frozen=True)
class SortStats:
    sort_entry_count: int
    polygon_entry_count: int
    possible_polygon_pair_count: int
    x_active_pair_count: int
    bounds_candidate_pair_count: int
    exact_test_count: int
    accepted_edge_count: int
    cycle_detected: bool
    sort_duration_seconds: float
    candidate_strategy: str
    skipped_pair_count: int = 0
    exact_backend: str = "python"
    taichi_pair_count: int = 0
    python_pair_count: int = 0
    fallback_pair_count: int = 0
    backend_diagnostic: str = ""
    backend_initialization_ns: int = 0
    backend_first_use_ns: int = 0
    broad_phase_backend: str = "python"
    broad_phase_polygon_count: int = 0
    broad_phase_taichi_count: int = 0
    broad_phase_python_count: int = 0
    broad_phase_fallback_count: int = 0
    broad_phase_diagnostic: str = ""
    broad_phase_initialization_ns: int = 0
    broad_phase_first_use_ns: int = 0
    broad_phase_packing_ns: int = 0
    broad_phase_kernel_ns: int = 0
    broad_phase_reconstruction_ns: int = 0


@dataclass(frozen=True)
class ExactTestOutcome:
    edges: tuple[tuple[int, int], ...]
    exact_backend: str
    taichi_pair_count: int
    python_pair_count: int
    fallback_pair_count: int = 0
    diagnostic: str = ""
    initialization_ns: int = 0
    first_use_ns: int = 0


@dataclass(frozen=True)
class StageBackendStats:
    backend: str = "python"
    accelerated_count: int = 0
    python_count: int = 0
    fallback_count: int = 0
    diagnostic: str = ""
    initialization_ns: int = 0
    first_use_ns: int = 0
    packing_ns: int = 0
    kernel_ns: int = 0
    reconstruction_ns: int = 0


@dataclass(frozen=True)
class BroadPhaseResult:
    pairs: tuple[tuple[int, int], ...]
    x_active_pair_count: int
    diagnostics: StageBackendStats
    bounds: dict[int, _ProjectedBounds] | None = None


@dataclass(frozen=True)
class RenderStats:
    packet_count: int
    clipped_count: int
    projected_count: int
    emitted_count: int
    cycle_detected: bool = False
    sort_stats: SortStats | None = None
    reuse_camera_transforms: bool = True
    projection_stats: StageBackendStats = StageBackendStats()
    styled_edge_segments: int = 0
    styled_edge_lines: int = 0
    legacy_mesh_edges: bool = False


class RenderSorter(Protocol):
    def sort(
        self,
        entries: Iterable[ProjectedRenderEntry],
        frame: FrameContext | None = None,
    ) -> SortResult:
        ...


class ExactTestBackend(Protocol):
    def test_overlaps(
        self,
        entries: Sequence[ProjectedRenderEntry],
        candidate_pairs: Sequence[tuple[int, int]],
        frame: FrameContext,
        *,
        overlap_area_epsilon: float,
        depth_epsilon: float,
    ) -> ExactTestOutcome:
        ...


class BroadPhaseBackend(Protocol):
    def generate(self, entries: Sequence[ProjectedRenderEntry]) -> BroadPhaseResult:
        ...


def _cross_2d(first: Vec2, second: Vec2) -> float:
    return first[0] * second[1] - first[1] * second[0]


def _signed_polygon_area(points: Sequence[Vec2]) -> float:
    return 0.5 * sum(
        _cross_2d(points[index], points[(index + 1) % len(points)])
        for index in range(len(points))
    )


_SCREEN_OVERLAP_EPSILON = 1e-7


def convex_screen_polygons_overlap(
    first: Sequence[Vec2],
    second: Sequence[Vec2],
    epsilon: float = _SCREEN_OVERLAP_EPSILON,
) -> bool:
    if len(first) < 3 or len(second) < 3:
        return False
    for polygon in (first, second):
        for index, start in enumerate(polygon):
            end = polygon[(index + 1) % len(polygon)]
            edge = (end[0] - start[0], end[1] - start[1])
            axis = (-edge[1], edge[0])
            first_min, first_max = _project_polygon_axis(first, axis)
            second_min, second_max = _project_polygon_axis(second, axis)
            if first_max < second_min + epsilon or second_max < first_min + epsilon:
                return False
    return True


def _project_polygon_axis(points: Sequence[Vec2], axis: Vec2) -> tuple[float, float]:
    projected = [point[0] * axis[0] + point[1] * axis[1] for point in points]
    return min(projected), max(projected)


def _line_intersection(
    segment_start: Vec2,
    segment_end: Vec2,
    clip_start: Vec2,
    clip_end: Vec2,
) -> Vec2:
    segment = (segment_end[0] - segment_start[0], segment_end[1] - segment_start[1])
    clip = (clip_end[0] - clip_start[0], clip_end[1] - clip_start[1])
    denominator = _cross_2d(segment, clip)
    if abs(denominator) <= 1e-12:
        return segment_end
    offset = (clip_start[0] - segment_start[0], clip_start[1] - segment_start[1])
    amount = _cross_2d(offset, clip) / denominator
    return (
        segment_start[0] + amount * segment[0],
        segment_start[1] + amount * segment[1],
    )


def _convex_polygon_intersection(subject: Sequence[Vec2], clip: Sequence[Vec2]) -> list[Vec2]:
    if len(subject) < 3 or len(clip) < 3:
        return []
    orientation = 1.0 if _signed_polygon_area(clip) >= 0.0 else -1.0
    output = list(subject)
    for clip_index, clip_start in enumerate(clip):
        if not output:
            return []
        clip_end = clip[(clip_index + 1) % len(clip)]
        edge = (clip_end[0] - clip_start[0], clip_end[1] - clip_start[1])

        def inside(point: Vec2) -> bool:
            offset = (point[0] - clip_start[0], point[1] - clip_start[1])
            return orientation * _cross_2d(edge, offset) >= -1e-7

        input_points = output
        output = []
        previous = input_points[-1]
        previous_inside = inside(previous)
        for current in input_points:
            current_inside = inside(current)
            if current_inside != previous_inside:
                output.append(_line_intersection(previous, current, clip_start, clip_end))
            if current_inside:
                output.append(current)
            previous = current
            previous_inside = current_inside
    return output


def _plane_from_camera_points(points: Sequence[Vec3]) -> tuple[Vec3, Vec3] | None:
    if len(points) < 3:
        return None
    origin = points[0]
    for second_index in range(1, len(points) - 1):
        for third_index in range(second_index + 1, len(points)):
            normal = cross(
                subtract(points[second_index], origin),
                subtract(points[third_index], origin),
            )
            if dot(normal, normal) > 1e-12:
                return origin, normal
    return None


def ray_plane_depth(
    screen_point: Vec2,
    camera_points: Sequence[Vec3],
    frame: FrameContext,
) -> float | None:
    plane = _plane_from_camera_points(camera_points)
    if plane is None:
        return None
    origin, normal = plane
    center_x, center_y = frame.viewport.center
    focal_length = frame.camera.focal_length(frame.viewport)
    ray = (
        (screen_point[0] - center_x) / focal_length,
        (screen_point[1] - center_y) / focal_length,
        1.0,
    )
    denominator = dot(normal, ray)
    if abs(denominator) <= 1e-12:
        return None
    depth = dot(normal, origin) / denominator
    return depth if depth >= frame.camera.near_plane else None


def overlapping_polygon_depths(
    first: ProjectedRenderEntry,
    second: ProjectedRenderEntry,
    frame: FrameContext,
    overlap_area_epsilon: float = 0.25,
) -> tuple[float, float] | None:
    if first.kind != "polygon" or second.kind != "polygon":
        return None
    if not convex_screen_polygons_overlap(first.points, second.points):
        return None
    overlap = _convex_polygon_intersection(first.points, second.points)
    if len(overlap) < 3 or abs(_signed_polygon_area(overlap)) <= overlap_area_epsilon:
        return None
    sample = (
        sum(point[0] for point in overlap) / len(overlap),
        sum(point[1] for point in overlap) / len(overlap),
    )
    first_depth = ray_plane_depth(sample, first.camera_points, frame)
    second_depth = ray_plane_depth(sample, second.camera_points, frame)
    if first_depth is None or second_depth is None:
        return None
    return first_depth, second_depth


def _python_exact_test_outcome(
    entries: Sequence[ProjectedRenderEntry],
    candidate_pairs: Iterable[tuple[int, int]],
    frame: FrameContext,
    *,
    overlap_area_epsilon: float,
    depth_epsilon: float,
    fallback_pair_count: int = 0,
    diagnostic: str = "",
    initialization_ns: int = 0,
    first_use_ns: int = 0,
) -> ExactTestOutcome:
    edges: list[tuple[int, int]] = []
    pair_count = 0
    for first_index, second_index in candidate_pairs:
        pair_count += 1
        depths = overlapping_polygon_depths(
            entries[first_index],
            entries[second_index],
            frame,
            overlap_area_epsilon=overlap_area_epsilon,
        )
        if depths is None or abs(depths[0] - depths[1]) <= depth_epsilon:
            continue
        farther = first_index if depths[0] > depths[1] else second_index
        nearer = second_index if farther == first_index else first_index
        edges.append((farther, nearer))
    if fallback_pair_count > pair_count:
        raise ValueError("Python fallback count exceeds the exact-test pair count")
    return ExactTestOutcome(
        edges=tuple(edges),
        exact_backend="python",
        taichi_pair_count=0,
        python_pair_count=pair_count,
        fallback_pair_count=fallback_pair_count,
        diagnostic=diagnostic,
        initialization_ns=initialization_ns,
        first_use_ns=first_use_ns,
    )


@dataclass(frozen=True)
class _ProjectedBounds:
    min_x: float
    min_y: float
    max_x: float
    max_y: float


@dataclass(frozen=True)
class _CandidatePairMetrics:
    x_active_pair_count: int
    bounds_candidate_pair_count: int


def _polygon_entry_indices(entries: Sequence[ProjectedRenderEntry]) -> tuple[int, ...]:
    return tuple(
        index
        for index, entry in enumerate(entries)
        if entry.kind == "polygon" and len(entry.points) >= 3
    )


def _screen_bounds(points: Sequence[Vec2]) -> _ProjectedBounds:
    xs, ys = zip(*points)
    return _ProjectedBounds(min_x=min(xs), min_y=min(ys), max_x=max(xs), max_y=max(ys))


def _entry_screen_bounds(entries: Sequence[ProjectedRenderEntry]) -> dict[int, _ProjectedBounds]:
    return {
        index: _screen_bounds(entries[index].points)
        for index in _polygon_entry_indices(entries)
    }


def _bounds_overlap(first: _ProjectedBounds, second: _ProjectedBounds) -> bool:
    if first.max_x < second.min_x or second.max_x < first.min_x:
        return False
    if first.max_y < second.min_y or second.max_y < first.min_y:
        return False
    return True


def _all_pairs_candidate_pairs(
    entries: Sequence[ProjectedRenderEntry],
) -> tuple[tuple[tuple[int, int], ...], _CandidatePairMetrics, dict[int, _ProjectedBounds]]:
    polygon_indices = _polygon_entry_indices(entries)
    bounds_by_index = _entry_screen_bounds(entries)
    candidate_pairs = tuple(
        (polygon_indices[first_offset], polygon_indices[second_offset])
        for first_offset in range(len(polygon_indices))
        for second_offset in range(first_offset + 1, len(polygon_indices))
    )
    pair_count = len(candidate_pairs)
    return (
        candidate_pairs,
        _CandidatePairMetrics(
            x_active_pair_count=pair_count,
            bounds_candidate_pair_count=pair_count,
        ),
        bounds_by_index,
    )


def _sweep_candidate_pairs(
    entries: Sequence[ProjectedRenderEntry],
) -> tuple[tuple[tuple[int, int], ...], _CandidatePairMetrics, dict[int, _ProjectedBounds]]:
    bounds_by_index = _entry_screen_bounds(entries)
    sweep_order = sorted(
        bounds_by_index,
        key=lambda index: (bounds_by_index[index].min_x, index),
    )

    active: list[int] = []
    candidate_pairs: list[tuple[int, int]] = []
    x_active_pair_count = 0
    for current_index in sweep_order:
        current_bounds = bounds_by_index[current_index]
        active = [
            other_index
            for other_index in active
            if bounds_by_index[other_index].max_x >= current_bounds.min_x
        ]
        x_active_pair_count += len(active)
        for other_index in active:
            other_bounds = bounds_by_index[other_index]
            if not _bounds_overlap(current_bounds, other_bounds):
                continue
            candidate_pairs.append((min(other_index, current_index), max(other_index, current_index)))
        active.append(current_index)

    return (
        tuple(candidate_pairs),
        _CandidatePairMetrics(
            x_active_pair_count=x_active_pair_count,
            bounds_candidate_pair_count=len(candidate_pairs),
        ),
        bounds_by_index,
    )


def _filter_coplanar_edge_pairs(
    entries: Sequence[ProjectedRenderEntry],
    candidate_pairs: tuple[tuple[int, int], ...],
) -> tuple[tuple[int, int], ...]:
    edge_maps: dict[int, dict[tuple[Vec2, Vec2], tuple[Vec2, Vec2]]] = {}
    for index in {index for pair in candidate_pairs for index in pair}:
        entry = entries[index]
        if entry.horizontal_plane is None:
            continue
        edges: dict[tuple[Vec2, Vec2], tuple[Vec2, Vec2]] = {}
        for offset, start in enumerate(entry.points):
            end = entry.points[(offset + 1) % len(entry.points)]
            if start != end:
                edges[min(start, end), max(start, end)] = (start, end)
        edge_maps[index] = edges

    kept = []
    for first_index, second_index in candidate_pairs:
        first = entries[first_index]
        second = entries[second_index]
        first_edges = edge_maps.get(first_index)
        second_edges = edge_maps.get(second_index)
        if first_edges is not None and second_edges is not None and first.horizontal_plane == second.horizontal_plane:
            for key, (start, end) in first_edges.items():
                if key not in second_edges:
                    continue
                # This is the same separating axis and tolerance used by the exact test.
                axis = (start[1] - end[1], end[0] - start[0])
                first_min, first_max = _project_polygon_axis(first.points, axis)
                second_min, second_max = _project_polygon_axis(second.points, axis)
                if first_max < second_min + _SCREEN_OVERLAP_EPSILON or second_max < first_min + _SCREEN_OVERLAP_EPSILON:
                    break
            else:
                kept.append((first_index, second_index))
        else:
            kept.append((first_index, second_index))
    return tuple(kept)


def _sort_stats(
    entries: Sequence[ProjectedRenderEntry],
    *,
    bounds_by_index: dict[int, _ProjectedBounds],
    candidate_metrics: _CandidatePairMetrics,
    exact_test_count: int,
    accepted_edge_count: int,
    cycle_detected: bool,
    sort_duration_seconds: float,
    candidate_strategy: str,
    exact_test_outcome: ExactTestOutcome,
    broad_phase_stats: StageBackendStats,
) -> SortStats:
    polygon_entry_count = len(bounds_by_index)
    return SortStats(
        sort_entry_count=len(entries),
        polygon_entry_count=polygon_entry_count,
        possible_polygon_pair_count=polygon_entry_count * (polygon_entry_count - 1) // 2,
        x_active_pair_count=candidate_metrics.x_active_pair_count,
        bounds_candidate_pair_count=candidate_metrics.bounds_candidate_pair_count,
        exact_test_count=exact_test_count,
        accepted_edge_count=accepted_edge_count,
        cycle_detected=cycle_detected,
        sort_duration_seconds=sort_duration_seconds,
        candidate_strategy=candidate_strategy,
        skipped_pair_count=candidate_metrics.bounds_candidate_pair_count - exact_test_count,
        exact_backend=exact_test_outcome.exact_backend,
        taichi_pair_count=exact_test_outcome.taichi_pair_count,
        python_pair_count=exact_test_outcome.python_pair_count,
        fallback_pair_count=exact_test_outcome.fallback_pair_count,
        backend_diagnostic=exact_test_outcome.diagnostic,
        backend_initialization_ns=exact_test_outcome.initialization_ns,
        backend_first_use_ns=exact_test_outcome.first_use_ns,
        broad_phase_backend=broad_phase_stats.backend,
        broad_phase_polygon_count=polygon_entry_count,
        broad_phase_taichi_count=broad_phase_stats.accelerated_count,
        broad_phase_python_count=broad_phase_stats.python_count,
        broad_phase_fallback_count=broad_phase_stats.fallback_count,
        broad_phase_diagnostic=broad_phase_stats.diagnostic,
        broad_phase_initialization_ns=broad_phase_stats.initialization_ns,
        broad_phase_first_use_ns=broad_phase_stats.first_use_ns,
        broad_phase_packing_ns=broad_phase_stats.packing_ns,
        broad_phase_kernel_ns=broad_phase_stats.kernel_ns,
        broad_phase_reconstruction_ns=broad_phase_stats.reconstruction_ns,
    )


class AverageDepthSorter:
    def sort(self, entries: Iterable[ProjectedRenderEntry], frame: FrameContext | None = None) -> SortResult:
        ordered = tuple(
            sorted(
                entries,
                key=lambda entry: (-entry.average_depth, entry.stable_index),
            )
        )
        return SortResult(entries=ordered, cycle_detected=False)


class OverlapDepthSorter:
    def __init__(
        self,
        *,
        overlap_area_epsilon: float = 0.25,
        depth_epsilon: float = 1e-5,
        use_sweep_and_prune: bool = True,
        use_coplanar_edge_filter: bool = False,
        exact_test_backend: ExactTestBackend | None = None,
        broad_phase_backend: BroadPhaseBackend | None = None,
    ) -> None:
        self.overlap_area_epsilon = overlap_area_epsilon
        self.depth_epsilon = depth_epsilon
        self.use_sweep_and_prune = use_sweep_and_prune
        self.use_coplanar_edge_filter = use_coplanar_edge_filter
        self.exact_test_backend = exact_test_backend
        self.broad_phase_backend = broad_phase_backend
        self.last_sort_stats: SortStats | None = None
        self.last_exact_test_outcome: ExactTestOutcome | None = None
        self.last_broad_phase_stats = StageBackendStats()

    def sort(
        self, entries: Iterable[ProjectedRenderEntry], frame: FrameContext | None = None,
        *, measurements: StageMeasurements | None = None,
    ) -> SortResult:
        ordered_entries = tuple(entries)
        if frame is None:
            self.last_sort_stats = None
            self.last_exact_test_outcome = None
            self.last_broad_phase_stats = StageBackendStats()
            return AverageDepthSorter().sort(ordered_entries)

        start_time = perf_counter()
        candidate_strategy = "sweep_and_prune" if self.use_sweep_and_prune else "all_pairs"
        if measurements is None:
            candidate_pairs, candidate_metrics, bounds_by_index = self.generate_candidates(ordered_entries)
            edges = self.test_overlaps(ordered_entries, candidate_pairs, frame)
            result, accepted_edge_count = self.order_entries(ordered_entries, edges)
        else:
            candidate_pairs, candidate_metrics, bounds_by_index = measurements.measure(
                "broad_phase", self.generate_candidates, ordered_entries,
            )
            edges = measurements.measure("exact_tests", self.test_overlaps, ordered_entries, candidate_pairs, frame)
            result, accepted_edge_count = measurements.measure("topological_ordering", self.order_entries, ordered_entries, edges)
        exact_test_outcome = self.last_exact_test_outcome
        assert exact_test_outcome is not None
        sort_stats = _sort_stats(
            ordered_entries,
            bounds_by_index=bounds_by_index,
            candidate_metrics=candidate_metrics,
            exact_test_count=len(candidate_pairs),
            accepted_edge_count=accepted_edge_count,
            cycle_detected=result.cycle_detected,
            sort_duration_seconds=perf_counter() - start_time,
            candidate_strategy=candidate_strategy,
            exact_test_outcome=exact_test_outcome,
            broad_phase_stats=self.last_broad_phase_stats,
        )
        self.last_sort_stats = sort_stats
        return SortResult(result.entries, result.cycle_detected, sort_stats)

    def generate_candidates(
        self, entries: Sequence[ProjectedRenderEntry],
    ) -> tuple[tuple[tuple[int, int], ...], _CandidatePairMetrics, dict[int, _ProjectedBounds]]:
        if self.use_sweep_and_prune and self.broad_phase_backend is not None:
            result = self.broad_phase_backend.generate(entries)
            pairs = result.pairs
            bounds = result.bounds if result.bounds is not None else _entry_screen_bounds(entries)
            metrics = _CandidatePairMetrics(
                result.x_active_pair_count, len(pairs),
            )
            self.last_broad_phase_stats = result.diagnostics
        else:
            pairs, metrics, bounds = (
                _sweep_candidate_pairs(entries)
                if self.use_sweep_and_prune
                else _all_pairs_candidate_pairs(entries)
            )
            self.last_broad_phase_stats = StageBackendStats(
                backend="python",
                python_count=len(pairs),
            )
        if self.use_coplanar_edge_filter:
            pairs = _filter_coplanar_edge_pairs(entries, pairs)
        return pairs, metrics, bounds

    def test_overlaps(
        self,
        entries: Sequence[ProjectedRenderEntry],
        candidate_pairs: Iterable[tuple[int, int]],
        frame: FrameContext,
    ) -> tuple[tuple[int, int], ...]:
        if self.exact_test_backend is not None:
            pairs = tuple(candidate_pairs)
            outcome = self.exact_test_backend.test_overlaps(
                entries,
                pairs,
                frame,
                overlap_area_epsilon=self.overlap_area_epsilon,
                depth_epsilon=self.depth_epsilon,
            )
            if (
                outcome.taichi_pair_count < 0
                or outcome.python_pair_count < 0
                or outcome.fallback_pair_count < 0
                or outcome.taichi_pair_count + outcome.python_pair_count != len(pairs)
                or outcome.fallback_pair_count > outcome.python_pair_count
            ):
                raise RuntimeError("Exact-test backend returned inconsistent pair counts")
            self.last_exact_test_outcome = outcome
            return outcome.edges

        outcome = _python_exact_test_outcome(
            entries,
            candidate_pairs,
            frame,
            overlap_area_epsilon=self.overlap_area_epsilon,
            depth_epsilon=self.depth_epsilon,
        )
        self.last_exact_test_outcome = outcome
        return outcome.edges

    def order_entries(
        self,
        ordered_entries: Sequence[ProjectedRenderEntry],
        edges: Iterable[tuple[int, int]],
    ) -> tuple[SortResult, int]:
        entry_count = len(ordered_entries)
        successors: list[set[int]] = [set() for _ in ordered_entries]
        indegree = [0] * entry_count
        accepted_edge_count = 0
        for farther, nearer in edges:
            if nearer not in successors[farther]:
                successors[farther].add(nearer)
                indegree[nearer] += 1
                accepted_edge_count += 1

        ready: list[tuple[float, int, int]] = []
        for index, entry in enumerate(ordered_entries):
            if indegree[index] == 0:
                heapq.heappush(ready, (-entry.average_depth, entry.stable_index, index))

        ordered_indices: list[int] = []
        while ready:
            _, _, index = heapq.heappop(ready)
            ordered_indices.append(index)
            for successor in successors[index]:
                indegree[successor] -= 1
                if indegree[successor] == 0:
                    entry = ordered_entries[successor]
                    heapq.heappush(ready, (-entry.average_depth, entry.stable_index, successor))

        cycle_detected = len(ordered_indices) != entry_count
        if cycle_detected:
            fallback = AverageDepthSorter().sort(ordered_entries).entries
            return SortResult(entries=fallback, cycle_detected=True), accepted_edge_count
        return (
            SortResult(entries=tuple(ordered_entries[index] for index in ordered_indices)),
            accepted_edge_count,
        )