"""Full-pipeline Julia backend: one call per frame replaces projection, sorting and line occlusion.

Python packs the frame's `WorldRenderPacket`s into NumPy buffers, `DcgRenderPipeline.render_frame!`
runs every numeric stage, and the result is unpacked into entries that `CpuRenderer3D.emit_entries`
consumes unchanged. Packets Julia does not project (images, billboards, text, streams) are
projected by the existing Python code and handed over as pre-projected entries so they still
take part in ordering and occlusion.

`juliacall` is imported only when a backend is constructed, never at module import.

A backend must be used from the thread that constructed it. Measured with juliacall 0.9.37 on Julia 1.13.4:
a call from another Python thread deadlocks with 1 Julia thread (the main Julia thread never gets to run
the `@threads` tasks), while it works with 4. A hang is worse than an error, so `run` refuses foreign
threads and the renderer falls back to the Python path with a visible reason.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, replace
import glob
import io
import math
import os
from pathlib import Path
import shutil
import sys
import threading
from time import perf_counter_ns
from typing import Any, Sequence

import numpy as np

from Animation.draw_in_window_3d_framework.math3d import ProjectionPipeline
from Animation.draw_in_window_3d_framework.objects import _material_is_translucent
from Animation.draw_in_window_3d_framework.renderer import (
    CpuRenderer3D, PipelineOutput, PreparedDrawEntry,
)
from Animation.draw_in_window_3d_framework.scene import (
    AnimationProjection, FrameContext, ImageMaterial, LineRenderLayer, OverlapDepthSorter,
    ProjectedRenderEntry, Scene3D, SortStats, StageBackendStats, WorldRenderPacket,
)
from Animation.ported_demos.julia_static_cache import StaticPacketCache

REPO_ROOT = Path(__file__).resolve().parents[2]
JULIA_PROJECT_DIR = REPO_ROOT / "julia"

# Must match julia/DcgRenderPipeline/src/common.jl.
KIND_SKIP, KIND_POLYGON, KIND_LINE, KIND_PRE_POLYGON, KIND_PRE_OTHER = 0, 1, 2, 3, 4
FLAG_CULL, FLAG_OCCLUDER, FLAG_UNDERLAY, FLAG_UTILITY_LINE, FLAG_HPLANE = 1, 2, 4, 8, 16
PKT_I_COLUMNS = 10
PKT_F_COLUMNS = 5
FRAME_LENGTH = 22
STATUS_OK = 1

_MATERIAL_CACHE_LIMIT = 4096


class JuliaUnavailableError(RuntimeError):
    """Julia, juliacall or the DcgRenderPipeline package could not be loaded."""


class JuliaThreadError(RuntimeError):
    """The Julia pipeline was called from a thread other than the one that created it."""


def find_julia_executable() -> str | None:
    configured = os.environ.get("PYTHON_JULIAPKG_EXE")
    if configured and Path(configured).is_file():
        return configured
    on_path = shutil.which("julia")
    if on_path:
        return on_path
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates = sorted(glob.glob(os.path.join(local, "Programs", "Julia-*", "bin", "julia.exe")))
        if candidates:
            return candidates[-1]
    return None


def julia_compatibility_warning(version: str) -> str | None:
    """Explain why juliapkg's requirements exclude `version`, or None when it is allowed or unknowable.

    The range juliapkg enforces combines juliacall's own `julia` entry with the OpenSSL
    version Python was built against, so it is read from juliapkg instead of hard-coded.
    """
    try:
        from juliapkg.compat import Version  # noqa: PLC0415 - juliapkg ships with juliacall
        from juliapkg.deps import find_requirements  # noqa: PLC0415

        with contextlib.redirect_stdout(io.StringIO()):  # juliapkg logs to stdout
            required, _packages = find_requirements()
        if not required or Version.parse(version) in required:
            return None
        return (
            f"Julia {version} is outside the {required} range required by juliacall and this "
            "Python's OpenSSL. It may still work, but juliacall does not support it; use a version "
            "inside the range for supported results."
        )
    except Exception:  # noqa: BLE001 - the check is advisory and must never block startup
        return None


def _configure_environment(threads: int) -> str:
    executable = find_julia_executable()
    if executable is None:
        raise JuliaUnavailableError(
            "Julia was not found. Install Julia, put it on PATH, or set PYTHON_JULIAPKG_EXE "
            "to the full path of julia."
        )
    # Setting the executable keeps juliapkg from downloading its own Julia.
    os.environ["PYTHON_JULIAPKG_EXE"] = executable
    os.environ.setdefault("PYTHON_JULIACALL_THREADS", str(threads))
    if threads > 1:
        # Julia's own signal handlers must stay on or worker threads crash the process.
        os.environ.setdefault("PYTHON_JULIACALL_HANDLE_SIGNALS", "yes")
    # juliapkg discovers <sys.path entry>/julia/juliapkg.json, which dev-installs the package.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    return executable


def frame_vector(renderer: CpuRenderer3D, frame: FrameContext) -> np.ndarray:
    """Frame constants with the exact values the Python reference computes (trig included)."""
    camera = frame.camera
    viewport = frame.viewport
    sorter = renderer.sorter
    yaw = math.radians(camera.yaw_deg)
    pitch = math.radians(camera.pitch_deg)
    center_x, center_y = viewport.center
    return np.array(
        [
            viewport.width, viewport.height, center_x, center_y,
            camera.focal_length(viewport), camera.distance(viewport), camera.near_plane,
            camera.target[0], camera.target[1], camera.target[2],
            math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch),
            frame.eye[0], frame.eye[1], frame.eye[2],
            sorter.overlap_area_epsilon, sorter.depth_epsilon, renderer.depth_epsilon,
            float(sorter.use_sweep_and_prune), float(sorter.use_coplanar_edge_filter),
        ],
        dtype=np.float64,
    )


@dataclass
class PackedFrame:
    frame: np.ndarray
    pkt_i: np.ndarray
    pkt_f: np.ndarray
    verts: np.ndarray
    edges: np.ndarray
    pre_screen: np.ndarray
    key_count: int
    # Entries Python projected itself, by packet index (images, billboards, text, streams).
    python_entries: dict[int, ProjectedRenderEntry]
    edge_meta: list[tuple[object, object]]


class FramePacker:
    """Turns packets into structure-of-arrays buffers; owns the per-material flag cache."""

    def __init__(self) -> None:
        self._materials: dict[int, tuple[object, bool, bool]] = {}

    def _material_flags(self, material: object) -> tuple[bool, bool]:
        """(line_occluder, translucent) of a material; the object is pinned so its id stays valid."""
        key = id(material)
        cached = self._materials.get(key)
        if cached is not None and cached[0] is material:
            return cached[1], cached[2]
        if len(self._materials) >= _MATERIAL_CACHE_LIMIT:
            self._materials.clear()
        flags = (bool(material.line_occluder), bool(_material_is_translucent(material)))  # type: ignore[attr-defined]
        self._materials[key] = (material, *flags)
        return flags

    def pack(
        self, renderer: CpuRenderer3D, packets: Sequence[WorldRenderPacket], frame: FrameContext,
    ) -> PackedFrame:
        sorter = renderer.sorter
        assert isinstance(sorter, OverlapDepthSorter)
        coplanar = sorter.use_coplanar_edge_filter
        pipeline: ProjectionPipeline | None = None
        rows_i: list[tuple[int, ...]] = []
        rows_f: list[tuple[float, ...]] = []
        verts: list[Sequence[float]] = []
        edges: list[tuple[int, int, int]] = []
        pre_screen: list[Sequence[float]] = []
        edge_meta: list[tuple[object, object]] = []
        key_ids: dict[object, int] = {}
        python_entries: dict[int, ProjectedRenderEntry] = {}

        def add_edges(face_edges: Sequence[tuple[object, int, int, object]]) -> tuple[int, int]:
            start = len(edges)
            for key, slot_a, slot_b, style in face_edges:
                key_id = key_ids.setdefault(key, len(key_ids))
                edges.append((slot_a, slot_b, key_id))
                edge_meta.append((key, style))
            return start, len(face_edges)

        for index, packet in enumerate(packets):
            kind = packet.kind
            row_i = (KIND_SKIP, 0, 0, 0, 0, 0, 0, 0, 0, 0)
            row_f = (0.0, 0.0, 0.0, 0.0, 0.0)
            if kind == "polygon":
                material = packet.material
                if (
                    not isinstance(material, ImageMaterial)
                    and not packet.billboard
                    and not packet.image_clip_to_viewport
                ):
                    normal = packet.normal
                    flags = FLAG_CULL if packet.cull_back_face and normal is not None else 0
                    if packet.line_occluder is not None:
                        occluder = packet.line_occluder
                        translucent = (
                            self._material_flags(material)[1] if material is not None else False
                        )
                    elif material is not None:
                        occluder, translucent = self._material_flags(material)
                    else:
                        occluder, translucent = True, False
                    if occluder:
                        flags |= FLAG_OCCLUDER
                    elif not translucent:
                        flags |= FLAG_UNDERLAY
                    points = packet.points
                    plane = 0.0
                    if coplanar and points and math.isfinite(points[0][2]) and all(
                        point[2] == points[0][2] for point in points
                    ):
                        flags |= FLAG_HPLANE
                        plane = points[0][2]
                    estart, ecount = add_edges(packet.face_edges) if packet.face_edges else (0, 0)
                    row_i = (KIND_POLYGON, flags, len(verts), len(points), estart, ecount, 0, 0, 0, 0)
                    nx, ny, nz = normal if normal is not None else (0.0, 0.0, 0.0)
                    row_f = (nx, ny, nz, plane, 0.0)
                    verts.extend(points)
                else:
                    if pipeline is None:
                        pipeline = ProjectionPipeline(frame.camera, frame.viewport)
                    entry = renderer._project_packet(packet, index, frame, pipeline)
                    if entry is not None:
                        python_entries[index] = entry
                        flags = FLAG_OCCLUDER if entry.line_occluder else 0
                        if renderer._is_utility_underlay(entry):
                            flags |= FLAG_UNDERLAY
                        plane = 0.0
                        if entry.horizontal_plane is not None:
                            flags |= FLAG_HPLANE
                            plane = entry.horizontal_plane
                        estart, ecount = add_edges(packet.face_edges) if packet.face_edges else (0, 0)
                        row_i = (
                            KIND_PRE_POLYGON, flags, len(verts), len(entry.camera_points),
                            estart, ecount, len(pre_screen), len(entry.points), 0, 0,
                        )
                        row_f = (0.0, 0.0, 0.0, plane, entry.average_depth)
                        verts.extend(entry.camera_points)
                        pre_screen.extend(entry.points)
            elif kind == "line":
                if len(packet.points) == 2:
                    flags = FLAG_UTILITY_LINE if packet.line_render_layer is LineRenderLayer.UTILITY else 0
                    row_i = (KIND_LINE, flags, len(verts), 2, 0, 0, 0, 0, 0, 0)
                    verts.extend(packet.points)
            else:
                if pipeline is None:
                    pipeline = ProjectionPipeline(frame.camera, frame.viewport)
                entry = renderer._project_packet(packet, index, frame, pipeline)
                if entry is not None:
                    python_entries[index] = entry
                    if kind == "text":
                        row_i = (KIND_PRE_OTHER, 0, 0, 0, 0, 0, len(pre_screen), len(entry.points), 0, 0)
                        row_f = (0.0, 0.0, 0.0, 0.0, entry.average_depth)
                        pre_screen.extend(entry.points)
            rows_i.append(row_i)
            rows_f.append(row_f)

        count = len(rows_i)
        return PackedFrame(
            frame=frame_vector(renderer, frame),
            pkt_i=np.array(rows_i, dtype=np.int32).reshape(count, PKT_I_COLUMNS),
            pkt_f=np.array(rows_f, dtype=np.float64).reshape(count, PKT_F_COLUMNS),
            verts=np.array(verts, dtype=np.float64).reshape(len(verts), 3),
            edges=np.array(edges, dtype=np.int32).reshape(len(edges), 3),
            pre_screen=np.array(pre_screen, dtype=np.float64).reshape(len(pre_screen), 2),
            key_count=len(key_ids),
            python_entries=python_entries,
            edge_meta=edge_meta,
        )


def _to_numpy(vector: Any) -> np.ndarray:
    return np.asarray(vector)


def reference_pipeline(
    renderer: CpuRenderer3D, packets: Sequence[WorldRenderPacket], frame: FrameContext,
) -> PipelineOutput:
    """The Python pipeline as `CpuRenderer3D.render` runs it, up to (excluding) node creation."""
    entries, clipped_count = renderer.project_packets(packets, frame)
    overlay: list[ProjectedRenderEntry] = []
    background: list[ProjectedRenderEntry] = []
    projected: list[ProjectedRenderEntry] = []
    utility_lines: list[ProjectedRenderEntry] = []
    for entry in entries:
        if entry.kind == "stream":
            if entry.animation_projection is AnimationProjection.PERSISTENT_OVERLAY:
                overlay.append(entry)
                continue
            if entry.animation_projection is AnimationProjection.PREPROJECTED_BACKGROUND:
                background.append(entry)
                continue
        if entry.kind == "line" and entry.line_render_layer is LineRenderLayer.UTILITY:
            utility_lines.append(entry)
            continue
        projected.append(entry)
    result = renderer.sorter.sort(projected, frame)
    underlay = tuple(entry for entry in result.entries if renderer._is_utility_underlay(entry))
    primary = tuple(entry for entry in result.entries if not renderer._is_utility_underlay(entry))
    emission: list[ProjectedRenderEntry] = []
    for entry in underlay:
        emission.append(entry)
        emission.extend(background)
    emission.extend(utility_lines)
    emission.extend(primary)
    prepared = renderer.prepare_line_occlusion(
        emission, tuple(entry for entry in primary if entry.kind == "polygon"), frame,
    )
    segment_total = sum(len(draw.entry.edge_segments) for draw in prepared)
    owners = {
        segment[0]: index
        for index, draw in enumerate(prepared) for segment in draw.entry.edge_segments
    }
    line_total = sum(
        1 for index, draw in enumerate(prepared)
        for segment in draw.entry.edge_segments if owners[segment[0]] == index
    )
    return PipelineOutput(
        prepared=prepared, overlay_entries=tuple(overlay), clipped_count=clipped_count,
        projected_count=len(projected), cycle_detected=result.cycle_detected,
        sort_stats=result.sort_stats, projection_stats=StageBackendStats(),
        styled_edge_segments=segment_total, styled_edge_lines=line_total, stage_durations_ns={},
    )


class JuliaRenderPipeline:
    """`PipelineBackend` implementation backed by the `DcgRenderPipeline` Julia package."""

    def __init__(
        self, *, threads: int = 1, debug_camera_points: bool = False, cache_static: bool = False,
    ) -> None:
        if threads < 1:
            raise ValueError("threads must be at least 1")
        self.requested_threads = threads
        self.debug_camera_points = debug_camera_points
        self._owner_thread = threading.get_ident()
        self.initialization_ns = 0
        self.first_use_ns = 0
        self.frames_rendered = 0
        self.julia_version = ""
        self.compatibility_warning: str | None = None
        self.thread_count = 0
        self.packer = FramePacker()
        self.static_cache = StaticPacketCache() if cache_static else None
        self._collected_packets: tuple[WorldRenderPacket, ...] | None = None
        self._cached_static_packets: tuple[WorldRenderPacket | None, ...] | None = None
        self._cached_packed: PackedFrame | None = None
        self._cached_coplanar: bool | None = None
        self._jl: Any = None
        self._render: Any = None
        self._workspace: Any = None
        self._counter_names: list[str] = []
        self._timing_names: list[str] = []
        self._initialize()

    def _initialize(self) -> None:
        started = perf_counter_ns()
        _configure_environment(self.requested_threads)
        try:
            from juliacall import Main as jl  # noqa: PLC0415 - deferred so default launches never import it
        except Exception as error:
            raise JuliaUnavailableError(
                f"juliacall could not start Julia: {type(error).__name__}: {error}"
            ) from error
        try:
            jl.seval("using DcgRenderPipeline")
            module = jl.DcgRenderPipeline
            self._render = jl.seval("DcgRenderPipeline.render_frame!")
            self._workspace = module.Workspace()
            self._counter_names = [str(name) for name in module.counter_names()]
            self._timing_names = [str(name) for name in module.timing_names()]
            self.thread_count = int(jl.seval("Threads.nthreads()"))
            self.julia_version = str(jl.seval("string(VERSION)"))
            self.compatibility_warning = julia_compatibility_warning(self.julia_version)
        except Exception as error:
            raise JuliaUnavailableError(
                f"DcgRenderPipeline failed to load: {type(error).__name__}: {error}"
            ) from error
        self._jl = jl
        self.initialization_ns = perf_counter_ns() - started

    def supports(self, renderer: CpuRenderer3D) -> bool:
        sorter = renderer.sorter
        return (
            isinstance(sorter, OverlapDepthSorter)
            and sorter.exact_test_backend is None
            and sorter.broad_phase_backend is None
        )

    def collect_packets(
        self, renderer: CpuRenderer3D, scene: Scene3D, frame: FrameContext,
    ) -> tuple[WorldRenderPacket, ...]:
        if self.static_cache is None:
            return tuple(renderer._collect_packets(scene, frame))
        self._collected_packets = self.static_cache.collect(scene, frame)
        return self._collected_packets

    def _pack(
        self, renderer: CpuRenderer3D, packets: Sequence[WorldRenderPacket], frame: FrameContext,
    ) -> PackedFrame:
        cache = self.static_cache
        if cache is None or packets is not self._collected_packets or renderer.legacy_mesh_edges:
            return self.packer.pack(renderer, packets, frame)
        mask = cache.static_mask
        static = tuple(packet if is_static else None for packet, is_static in zip(packets, mask))
        dynamic_indices = [index for index, is_static in enumerate(mask) if not is_static]
        sorter = renderer.sorter
        assert isinstance(sorter, OverlapDepthSorter)
        previous = self._cached_static_packets
        reusable = (
            previous is not None
            and len(previous) == len(static)
            and all(old is new for old, new in zip(previous, static))
            and self._cached_coplanar == sorter.use_coplanar_edge_filter
            and self._cached_packed is not None
            and not any(packets[index].face_edges for index in dynamic_indices)
        )
        if reusable:
            packed = self._cached_packed
            assert packed is not None
            dynamic = self.packer.pack(renderer, [packets[index] for index in dynamic_indices], frame)
            old_rows = packed.pkt_i[dynamic_indices]
            compatible = np.array_equal(old_rows[:, (0, 3, 5, 7)], dynamic.pkt_i[:, (0, 3, 5, 7)])
            if compatible:
                for start_col, count_col, destination, source in (
                    (2, 3, packed.verts, dynamic.verts),
                    (6, 7, packed.pre_screen, dynamic.pre_screen),
                ):
                    source_start = 0
                    group_start = group_count = 0
                    for row in old_rows:
                        start, count = int(row[start_col]), int(row[count_col])
                        if not count:
                            continue
                        if group_count and start != group_start + group_count:
                            destination[group_start:group_start + group_count] = source[source_start:source_start + group_count]
                            source_start += group_count
                            group_count = 0
                        if not group_count:
                            group_start = start
                        group_count += count
                    if group_count:
                        destination[group_start:group_start + group_count] = source[source_start:source_start + group_count]
                rows = dynamic.pkt_i.copy()
                rows[:, (2, 4, 6)] = old_rows[:, (2, 4, 6)]
                packed.pkt_i[dynamic_indices] = rows
                packed.pkt_f[dynamic_indices] = dynamic.pkt_f
                packed.frame = dynamic.frame
                packed.python_entries = {
                    dynamic_indices[index]: replace(entry, stable_index=dynamic_indices[index])
                    for index, entry in dynamic.python_entries.items()
                }
                return packed
        packed = self.packer.pack(renderer, packets, frame)
        self._cached_static_packets = static
        self._cached_coplanar = sorter.use_coplanar_edge_filter
        self._cached_packed = packed
        return packed

    def run(
        self, renderer: CpuRenderer3D, packets: Sequence[WorldRenderPacket], frame: FrameContext,
    ) -> PipelineOutput | None:
        if not self.supports(renderer):
            return None
        if threading.get_ident() != self._owner_thread:
            raise JuliaThreadError(
                "the Julia pipeline must be called from the thread that created it "
                "(calls from other threads can deadlock the Julia scheduler)"
            )
        started = perf_counter_ns()
        packed = self._pack(renderer, packets, frame)
        packed_ns = perf_counter_ns() - started
        if packets:
            called = perf_counter_ns()
            self._render(
                self._workspace, packed.frame, packed.pkt_i, packed.pkt_f, packed.verts,
                packed.edges, packed.pre_screen, packed.key_count,
            )
            call_ns = perf_counter_ns() - called
            if self.frames_rendered == 0:
                self.first_use_ns = call_ns
            self.frames_rendered += 1
        unpacking = perf_counter_ns()
        output = self._unpack(renderer, packets, frame, packed, packed_ns)
        return replace(
            output,
            projection_stats=replace(
                output.projection_stats, reconstruction_ns=perf_counter_ns() - unpacking,
            ),
        )

    def _unpack(
        self,
        renderer: CpuRenderer3D,
        packets: Sequence[WorldRenderPacket],
        frame: FrameContext,
        packed: PackedFrame,
        packed_ns: int,
    ) -> PipelineOutput:
        sorter = renderer.sorter
        assert isinstance(sorter, OverlapDepthSorter)
        count = len(packets)
        overlay_entries: list[ProjectedRenderEntry] = []
        background_entries: list[ProjectedRenderEntry] = []
        for index in sorted(packed.python_entries):
            entry = packed.python_entries[index]
            if entry.kind != "stream":
                continue
            if entry.animation_projection is AnimationProjection.PERSISTENT_OVERLAY:
                overlay_entries.append(entry)
            elif entry.animation_projection is AnimationProjection.PREPROJECTED_BACKGROUND:
                background_entries.append(entry)

        if count == 0:
            stats = StageBackendStats(
                backend="julia", initialization_ns=self.initialization_ns,
                first_use_ns=self.first_use_ns, packing_ns=packed_ns,
                diagnostic=f"{self.thread_count} Julia thread(s)",
            )
            return PipelineOutput(
                prepared=(), overlay_entries=tuple(overlay_entries), clipped_count=0,
                projected_count=0, cycle_detected=False, sort_stats=None,
                projection_stats=stats, styled_edge_segments=0, styled_edge_lines=0,
                stage_durations_ns={},
            )

        ws = self._workspace
        status = _to_numpy(ws.status).tolist()
        depth = _to_numpy(ws.depth).tolist()
        scr_start = _to_numpy(ws.scr_start).tolist()
        scr_count = _to_numpy(ws.scr_count).tolist()
        eseg_start = _to_numpy(ws.eseg_start).tolist()
        eseg_count = _to_numpy(ws.eseg_count).tolist()
        lseg_start = _to_numpy(ws.lseg_start).tolist()
        lseg_count = _to_numpy(ws.lseg_count).tolist()
        sx = _to_numpy(ws.sx).tolist()
        sy = _to_numpy(ws.sy).tolist()
        eseg = _to_numpy(ws.eseg).tolist()
        eseg_src = _to_numpy(ws.eseg_src).tolist()
        eseg_draw = _to_numpy(ws.eseg_draw).tolist()
        lseg = _to_numpy(ws.lseg).tolist()
        order = _to_numpy(ws.order).tolist()
        order_underlay = _to_numpy(ws.order_underlay).tolist()
        counters = dict(zip(self._counter_names, _to_numpy(ws.counters).tolist()))
        timings = dict(zip(self._timing_names, _to_numpy(ws.timings).tolist()))
        if self.debug_camera_points:
            cam_x = _to_numpy(ws.cam_x).tolist()
            cam_y = _to_numpy(ws.cam_y).tolist()
            cam_z = _to_numpy(ws.cam_z).tolist()

        kinds = packed.pkt_i[:, 0]
        julia_projected = np.isin(kinds, (KIND_POLYGON, KIND_LINE))
        julia_ok = int(np.count_nonzero(np.asarray(status, dtype=np.int8)[julia_projected] == STATUS_OK))
        clipped_count = count - julia_ok - len(packed.python_entries)

        edge_meta = packed.edge_meta
        kind_list = packed.pkt_i[:, 0].tolist()
        flag_list = packed.pkt_i[:, 1].tolist()
        vstart_list = packed.pkt_i[:, 2].tolist()
        vcount_list = packed.pkt_i[:, 3].tolist()
        use_coplanar = sorter.use_coplanar_edge_filter

        def owned_segments(p: int) -> tuple[tuple[object, object, tuple[float, float], tuple[float, float]], ...]:
            total = eseg_count[p]
            if not total:
                return ()
            segments = []
            start = eseg_start[p]
            for segment in range(start, start + total):
                if eseg_draw[segment]:
                    key, style = edge_meta[eseg_src[segment]]
                    base = 4 * segment
                    segments.append((
                        key, style, (eseg[base], eseg[base + 1]), (eseg[base + 2], eseg[base + 3]),
                    ))
            return tuple(segments)

        def camera_points(p: int) -> tuple[tuple[float, float, float], ...]:
            if not self.debug_camera_points:
                return ()
            first = vstart_list[p]
            return tuple(
                (cam_x[row], cam_y[row], cam_z[row])
                for row in range(first, first + vcount_list[p])
            )

        prepared: list[PreparedDrawEntry] = []
        for p, underlay in zip(order, order_underlay):
            kind = kind_list[p]
            packet = packets[p]
            line_segments: tuple[tuple[tuple[float, float], tuple[float, float]], ...] = ()
            if kind == KIND_POLYGON:
                start = scr_start[p]
                material = renderer._resolve_polygon_material(packet, frame)
                entry = ProjectedRenderEntry(
                    kind="polygon",
                    stable_index=p,
                    average_depth=depth[p],
                    points=tuple(zip(sx[start:start + scr_count[p]], sy[start:start + scr_count[p]])),
                    camera_points=camera_points(p),
                    material=material,
                    animation_projection=packet.animation_projection,
                    line_render_layer=packet.line_render_layer,
                    line_occluder=renderer._resolve_line_occluder(packet, material),
                    cache_key=packet.cache_key,
                    source_id=packet.source_id,
                    horizontal_plane=(
                        packet.points[0][2] if use_coplanar and flag_list[p] & FLAG_HPLANE else None
                    ),
                    projection_accelerated=True,
                    edge_segments=owned_segments(p),
                )
            elif kind == KIND_LINE:
                start = scr_start[p]
                entry = ProjectedRenderEntry(
                    kind="line",
                    stable_index=p,
                    average_depth=depth[p],
                    points=((sx[start], sy[start]), (sx[start + 1], sy[start + 1])),
                    camera_points=camera_points(p),
                    material=packet.material,
                    line_render_layer=packet.line_render_layer,
                    line_occluder=False,
                    source_id=packet.source_id,
                )
                first = lseg_start[p]
                line_segments = tuple(
                    ((lseg[4 * i], lseg[4 * i + 1]), (lseg[4 * i + 2], lseg[4 * i + 3]))
                    for i in range(first, first + lseg_count[p])
                )
            else:
                entry = packed.python_entries[p]
                if kind == KIND_PRE_POLYGON and eseg_count[p]:
                    entry = replace(entry, edge_segments=owned_segments(p))
            prepared.append(PreparedDrawEntry(entry, line_segments))
            if underlay:
                prepared.extend(PreparedDrawEntry(background) for background in background_entries)

        polygon_count = counters["polygon_count"]
        sort_ns = timings["broad_phase_ns"] + timings["exact_tests_ns"] + timings["ordering_ns"]
        sort_stats = SortStats(
            sort_entry_count=counters["projected_count"],
            polygon_entry_count=polygon_count,
            possible_polygon_pair_count=counters["possible_pair_count"],
            x_active_pair_count=counters["x_active_pair_count"],
            bounds_candidate_pair_count=counters["bounds_pair_count"],
            exact_test_count=counters["exact_test_count"],
            accepted_edge_count=counters["accepted_edge_count"],
            cycle_detected=bool(counters["cycle_detected"]),
            sort_duration_seconds=sort_ns / 1e9,
            candidate_strategy="sweep_and_prune" if sorter.use_sweep_and_prune else "all_pairs",
            skipped_pair_count=counters["bounds_pair_count"] - counters["exact_test_count"],
            exact_backend="julia",
            broad_phase_backend="julia",
            broad_phase_polygon_count=polygon_count,
        )
        stats = StageBackendStats(
            backend="julia",
            accelerated_count=int(np.count_nonzero(julia_projected)),
            python_count=count - int(np.count_nonzero(julia_projected)),
            diagnostic=f"{self.thread_count} Julia thread(s)",
            initialization_ns=self.initialization_ns,
            first_use_ns=self.first_use_ns,
            packing_ns=packed_ns,
            kernel_ns=int(timings["total_ns"]),
        )
        return PipelineOutput(
            prepared=tuple(prepared),
            overlay_entries=tuple(overlay_entries),
            clipped_count=clipped_count,
            projected_count=counters["projected_count"],
            cycle_detected=bool(counters["cycle_detected"]),
            sort_stats=sort_stats,
            projection_stats=stats,
            styled_edge_segments=counters["edge_segment_count"],
            styled_edge_lines=counters["edge_line_count"],
            stage_durations_ns={
                "broad_phase": int(timings["broad_phase_ns"]),
                "exact_tests": int(timings["exact_tests_ns"]),
                "topological_ordering": int(timings["ordering_ns"]),
                "line_occlusion": int(timings["line_occlusion_ns"] + timings["edge_ownership_ns"]),
            },
        )
