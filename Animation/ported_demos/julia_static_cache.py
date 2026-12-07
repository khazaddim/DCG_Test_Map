"""Conservative, automatically invalidated packet cache for the Julia experiment."""

from __future__ import annotations

from dataclasses import fields
from enum import Enum

from Animation.draw_in_window_3d_framework.objects import (
    Box3D, GroundPlane3D, Line3D, MeshEdgeStyle, Polygon3D, Polyline3D, TriangleMesh3D,
)
from Animation.draw_in_window_3d_framework.scene import FrameContext, Scene3D, SolidMaterial, WorldRenderPacket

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
        self.static_mask: tuple[bool, ...] = ()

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
            if type(value) is dict:
                pairs = tuple(value.items())
                if not all(self._is_immutable(key) and self._is_immutable(val) for key, val in pairs):
                    return _UNSUPPORTED
                values.append(pairs)
            elif self._is_immutable(value):
                values.append(value)
            else:
                return _UNSUPPORTED
        return tuple(values)

    def collect(self, scene: Scene3D, frame: FrameContext) -> tuple[WorldRenderPacket, ...]:
        if scene is not self._scene:
            self._scene = scene
            self._entries.clear()
            self._dynamic.clear()
            self._immutable.clear()
        packets: list[WorldRenderPacket] = []
        mask: list[bool] = []
        active: set[int] = set()
        for item in scene.iter_visible():
            key = id(item)
            active.add(key)
            signature = _UNSUPPORTED if self._dynamic.get(key) is item else self._signature(item)
            cached = self._entries.get(key)
            if signature is _UNSUPPORTED:
                if cached is not None:
                    self._immutable.clear()
                self._entries.pop(key, None)
                collected = tuple(item.collect(frame))
                is_static = False
            else:
                if cached is not None and cached[0] is item and cached[1] == signature:
                    collected = cached[2]
                    is_static = True
                elif cached is not None and cached[0] is item:
                    self._entries.pop(key)
                    self._dynamic[key] = item
                    self._immutable.clear()
                    collected = tuple(item.collect(frame))
                    is_static = False
                else:
                    collected = tuple(item.collect(frame))
                    self._entries[key] = (item, signature, collected)
                    is_static = True
            packets.extend(collected)
            mask.extend([is_static] * len(collected))
        if (self._entries.keys() | self._dynamic.keys()) - active:
            self._immutable.clear()
        self._entries = {key: value for key, value in self._entries.items() if key in active}
        self._dynamic = {key: value for key, value in self._dynamic.items() if key in active}
        self.static_mask = tuple(mask)
        return tuple(packets)
