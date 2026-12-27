"""Conservative, automatically invalidated packet cache for the Julia experiment."""

from __future__ import annotations

from dataclasses import fields
from enum import Enum

from Animation.draw_in_window_3d_framework.objects import (
    Box3D, GroundPlane3D, Line3D, MeshEdgeStyle, Polygon3D, Polyline3D, TriangleMesh3D,
    _TrackedEdgeStyles,
)
from Animation.draw_in_window_3d_framework.scene import (
    FrameContext, Renderable3D, Scene3D, SolidMaterial, WorldRenderPacket,
)

_SUPPORTED = (Box3D, GroundPlane3D, Line3D, Polygon3D, Polyline3D, TriangleMesh3D)
_FROZEN = (SolidMaterial, MeshEdgeStyle)
_UNSUPPORTED = object()
_FIELDS = {kind: fields(kind) for kind in (*_SUPPORTED, *_FROZEN)}


class StaticPacketCache:
    """Cache packets only when the complete supported object state is observable."""

    def __init__(self) -> None:
        self._scene: Scene3D | None = None
        self._entries: dict[int, tuple[object, object, tuple[WorldRenderPacket, ...]]] = {}
        self._dynamic: dict[int, object] = {}
        self._immutable: dict[int, tuple[object, bool]] = {}
        self._dirty: set[int] = set()
        self._layout_dirty = True
        self._packets: list[WorldRenderPacket] = []
        self._dynamic_slots: list[tuple[Renderable3D, int, int]] = []
        self.dynamic_indices: list[int] = []
        self.layout_revision = 0
        self.static_mask: tuple[bool, ...] = ()

    def _on_scene_change(self, item: Renderable3D | None) -> None:
        if item is None:
            self._layout_dirty = True
        else:
            self._dirty.add(id(item))

    def _is_immutable(self, value: object, *, cacheable: bool = True) -> bool:
        if value is None or type(value) in (bool, int, float, str, bytes) or isinstance(value, Enum):
            return True
        key = id(value)
        cached = self._immutable.get(key) if cacheable else None
        if cached is not None and cached[0] is value:
            return True
        if type(value) is tuple:
            result = all(self._is_immutable(item, cacheable=False) for item in value)
        elif type(value) in _FROZEN:
            result = all(
                self._is_immutable(getattr(value, item.name), cacheable=False)
                for item in _FIELDS[type(value)]
            )
        else:
            return False
        if result and cacheable:
            if len(self._immutable) >= 4096:
                self._immutable.pop(next(iter(self._immutable)))
            self._immutable[key] = (value, True)
        return result

    def _signature(self, item: object) -> object:
        if type(item) not in _SUPPORTED:
            return _UNSUPPORTED
        values = []
        for field in _FIELDS[type(item)]:
            if field.name == "_face_edge_cache":
                continue
            value = getattr(item, field.name)
            if type(value) is _TrackedEdgeStyles:
                if value._owner is None or value._owner() is not item:
                    return _UNSUPPORTED
                pairs = tuple(value.items())
                if not all(self._is_immutable(key) and self._is_immutable(val) for key, val in pairs):
                    return _UNSUPPORTED
                values.append(pairs)
            elif self._is_immutable(value):
                values.append(value)
            else:
                return _UNSUPPORTED
        return tuple(values)

    def _rebuild_layout(self, scene: Scene3D, frame: FrameContext) -> None:
        packets: list[WorldRenderPacket] = []
        mask: list[bool] = []
        slots: list[tuple[Renderable3D, int, int]] = []
        active: set[int] = set()
        for item in scene.iter_objects():
            key = id(item)
            active.add(key)
            cached = self._entries.get(key)
            if cached is not None and cached[0] is item:
                collected = cached[2] if item.visible else ()
                is_static = True
            elif self._dynamic.get(key) is item or self._signature(item) is _UNSUPPORTED:
                self._dynamic[key] = item
                collected = tuple(item.collect(frame)) if item.visible else ()
                is_static = False
            else:
                collected = tuple(item.collect(frame)) if item.visible else ()
                self._entries[key] = (item, None, collected)
                is_static = True
            if not is_static:
                slots.append((item, len(packets), len(collected)))
            packets.extend(collected)
            mask.extend([is_static] * len(collected))
        self._entries = {key: value for key, value in self._entries.items() if key in active}
        self._dynamic = {key: value for key, value in self._dynamic.items() if key in active}
        self._packets = packets
        self._dynamic_slots = slots
        self.static_mask = tuple(mask)
        self.dynamic_indices = [index for index, static in enumerate(mask) if not static]
        self.layout_revision += 1
        self._layout_dirty = False

    def collect(self, scene: Scene3D, frame: FrameContext) -> tuple[WorldRenderPacket, ...]:
        if scene is not self._scene:
            if self._scene is not None:
                self._scene._unsubscribe_changes(self._on_scene_change)
            self._scene = scene
            scene._subscribe_changes(self._on_scene_change)
            self._entries.clear()
            self._dynamic.clear()
            self._immutable.clear()
            self._dirty.clear()
            self._layout_dirty = True
        if type(scene) is not Scene3D or scene._shared_membership[0]:
            self._entries.clear()
            self._dynamic.clear()
            self._immutable.clear()
            self._dirty.clear()
            packets = tuple(packet for item in scene.iter_visible() for packet in item.collect(frame))
            self.static_mask = (False,) * len(packets)
            self.dynamic_indices = list(range(len(packets)))
            self.layout_revision += 1
            return packets
        for key in self._dirty:
            cached = self._entries.pop(key, None)
            if cached is not None:
                self._dynamic[key] = cached[0]
                self._layout_dirty = True
        self._dirty.clear()
        if self._layout_dirty:
            self._rebuild_layout(scene, frame)
        else:
            updates = [
                (start, count, tuple(item.collect(frame)) if item.visible else ())
                for item, start, count in self._dynamic_slots
            ]
            if any(len(collected) != count for _, count, collected in updates):
                self._rebuild_layout(scene, frame)
            else:
                for start, count, collected in updates:
                    self._packets[start:start + count] = collected
        return tuple(self._packets)
