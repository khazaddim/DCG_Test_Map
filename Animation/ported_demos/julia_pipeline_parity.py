"""Compare the Julia pipeline's output with the Python reference, entry by entry."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import os
import sys
from pathlib import Path
from typing import Sequence

from Animation.draw_in_window_3d_framework.renderer import PipelineOutput, PreparedDrawEntry

_ENTRY_FIELDS = (
    "kind", "stable_index", "average_depth", "points", "camera_points", "material",
    "animation_projection", "line_render_layer", "line_occluder", "image_points",
    "image_clip_to_viewport", "text", "text_size", "text_color", "cache_key", "billboard",
    "source_id", "horizontal_plane", "visible", "overlay_origin", "overlay_scale",
)
_SORT_STAT_FIELDS = (
    "sort_entry_count", "polygon_entry_count", "possible_polygon_pair_count",
    "x_active_pair_count", "bounds_candidate_pair_count", "exact_test_count",
    "accepted_edge_count", "cycle_detected", "skipped_pair_count",
)


def owned_edge_segments(prepared: Sequence[PreparedDrawEntry]) -> list[tuple]:
    """Edge segments each entry draws: the last entry carrying a key owns it."""
    owner: dict[object, int] = {}
    for index, draw in enumerate(prepared):
        for segment in draw.entry.edge_segments:
            owner[segment[0]] = index
    return [
        tuple(segment for segment in draw.entry.edge_segments if owner[segment[0]] == index)
        for index, draw in enumerate(prepared)
    ]


def compare_outputs(
    reference: PipelineOutput, actual: PipelineOutput, *, check_camera_points: bool = True,
    check_sort_stats: bool = True,
) -> list[str]:
    """Return human-readable mismatches; an empty list means bit-identical results."""
    problems: list[str] = []
    for name in ("clipped_count", "projected_count", "cycle_detected", "styled_edge_segments", "styled_edge_lines"):
        if getattr(reference, name) != getattr(actual, name):
            problems.append(f"{name}: reference {getattr(reference, name)} != actual {getattr(actual, name)}")
    if len(reference.prepared) != len(actual.prepared):
        problems.append(f"emission length {len(reference.prepared)} != {len(actual.prepared)}")
        return problems
    if len(reference.overlay_entries) != len(actual.overlay_entries):
        problems.append("overlay entry count differs")
    else:
        for first, second in zip(reference.overlay_entries, actual.overlay_entries):
            if first != second:
                problems.append(f"overlay entry {first.stable_index} differs")
    expected_owned = owned_edge_segments(reference.prepared)
    actual_owned = owned_edge_segments(actual.prepared)
    for position, (first, second) in enumerate(zip(reference.prepared, actual.prepared)):
        label = f"position {position} (packet {first.entry.stable_index})"
        for field_name in _ENTRY_FIELDS:
            if field_name == "camera_points" and not check_camera_points:
                continue
            if getattr(first.entry, field_name) != getattr(second.entry, field_name):
                problems.append(
                    f"{label} {field_name}: {getattr(first.entry, field_name)!r} != "
                    f"{getattr(second.entry, field_name)!r}"
                )
        if first.line_segments != second.line_segments:
            problems.append(f"{label} line segments: {first.line_segments!r} != {second.line_segments!r}")
        if expected_owned[position] != actual_owned[position]:
            problems.append(f"{label} owned edge segments differ")
        if len(problems) > 25:
            problems.append("... further mismatches omitted")
            break
    if check_sort_stats and reference.sort_stats is not None and actual.sort_stats is not None:
        for name in _SORT_STAT_FIELDS:
            if getattr(reference.sort_stats, name) != getattr(actual.sort_stats, name):
                problems.append(
                    f"sort_stats.{name}: {getattr(reference.sort_stats, name)} != "
                    f"{getattr(actual.sort_stats, name)}"
                )
    return problems


def _material_summary(material: object) -> tuple:
    return (
        type(material).__name__, getattr(material, "fill", None), getattr(material, "outline", None),
        getattr(material, "thickness", None), getattr(material, "line_occluder", None),
    )


def digest_output(output: PipelineOutput) -> str:
    """Stable hash of everything the renderer draws, for comparing runs across processes."""
    hasher = hashlib.sha256()
    owned = owned_edge_segments(output.prepared)
    owner_ordinals: dict[object, int] = {}

    def stable_key(key: object) -> object:
        # Edge keys start with the owning mesh's id(), which differs per process; number owners by first use.
        if isinstance(key, tuple) and key:
            return (owner_ordinals.setdefault(key[0], len(owner_ordinals)), *key[1:])
        return key

    for position, draw in enumerate(output.prepared):
        entry = draw.entry
        hasher.update(repr((
            entry.kind, entry.stable_index, entry.average_depth, entry.points, _material_summary(entry.material),
            entry.horizontal_plane, draw.line_segments,
            tuple((stable_key(segment[0]), segment[2], segment[3]) for segment in owned[position]),
        )).encode())
    hasher.update(repr((
        output.clipped_count, output.projected_count, output.cycle_detected, output.styled_edge_segments,
        output.styled_edge_lines,
    )).encode())
    return hasher.hexdigest()


_NODE_ATTRIBUTES = ("points", "p1", "p2", "p3", "p4", "color", "fill", "thickness", "uv1", "uv2", "uv3", "uv4")


def drawing_signature(node) -> tuple:
    """Type and geometry of a DearCyGui drawing subtree, for comparing what two renders draw."""
    attributes = []
    for name in _NODE_ATTRIBUTES:
        try:
            value = getattr(node, name)
        except Exception:  # noqa: BLE001 - attribute simply does not exist on this node type
            continue
        attributes.append((name, repr(value)))
    return (type(node).__name__, tuple(attributes), tuple(drawing_signature(child) for child in node.children))


def load_world(name: str, context) -> tuple:
    """Build a ported world's scene and avatar; `name` is e.g. `throne_room`."""
    module = importlib.import_module(f"Animation.ported_demos.{name}_hot_reload_world")
    texture = module.create_road_texture(context) if hasattr(module, "create_road_texture") else None
    try:
        return module.build_scene(texture)
    except TypeError:
        return module.build_scene()


def build_mixed_scene(context):
    """Small scene that exercises every packet kind: solids, styled boxes, images, billboards, text, streams, lines."""
    import dearcygui as dcg  # noqa: PLC0415

    from Animation.draw_in_window_3d_framework import (  # noqa: PLC0415
        AnimatedImageMaterial, AnimationProjection, Billboard3D, Box3D, DrawStream3D, GroundPlane3D, ImageMaterial,
        Line3D, LineRenderLayer, Polygon3D, Scene3D, SolidMaterial, Text3D,
    )

    def texture(rgba):
        item = dcg.Texture(context)
        item.set_value(memoryview(bytearray(bytes(rgba) * 4)).cast("B", shape=(2, 2, 4)))
        return item

    def stream_builder(ctx, parent, frame, index):
        dcg.DrawLine(ctx, parent=parent, p1=(0.0, 0.0), p2=(1.0, 1.0), color=(255, 255, 255), thickness=-1)

    red = texture((200, 60, 60, 255))
    green = (texture((80, 140, 90, 255)), texture((70, 120, 80, 255)))
    scene = Scene3D()
    scene.add(GroundPlane3D(bounds=(-320.0, -320.0, 320.0, 320.0), z=0.0, material=SolidMaterial(
        fill=(60, 96, 62), outline=None, thickness=-1.0, line_occluder=False)))
    scene.add(GroundPlane3D(bounds=(320.0, -320.0, 420.0, 320.0), z=0.0, material=SolidMaterial(
        fill=(86, 80, 60), outline=None, thickness=-1.0, line_occluder=False)))
    solid = SolidMaterial(fill=(150, 120, 90), outline=(10, 10, 10), thickness=1.5)
    for center, size in (
        ((0.0, 0.0, 40.0), (90.0, 90.0, 80.0)), ((50.0, 30.0, 25.0), (80.0, 60.0, 50.0)),
        ((-100.0, -70.0, 30.0), (70.0, 100.0, 60.0)), ((-60.0, 80.0, 20.0), (120.0, 40.0, 40.0)),
        ((150.0, -40.0, 45.0), (50.0, 50.0, 90.0)),
    ):
        scene.add(Box3D(center=center, size=size, material=solid))
    scene.add(Box3D(center=(110.0, 90.0, 30.0), size=(60.0, 60.0, 60.0), material=solid, face_materials=(
        None, None, ImageMaterial(texture=red, tessellation=2), ImageMaterial(texture=red, tessellation=1), None, None)))
    scene.add(Box3D(center=(-160.0, 20.0, 30.0), size=(50.0, 50.0, 60.0), material=SolidMaterial(
        fill=(120, 180, 220, 110), outline=None, thickness=-1.0, line_occluder=False)))
    scene.add(Polygon3D(
        points=((-40.0, -40.0, 90.0), (40.0, -40.0, 90.0), (40.0, 40.0, 90.0), (-40.0, 40.0, 90.0)),
        material=SolidMaterial(fill=(200, 70, 70, 120), outline=None, thickness=-1.0, line_occluder=False),
        cull_back_face=False))
    scene.add(Billboard3D(anchor=(-30.0, 120.0, 0.0), world_size=(40.0, 70.0), material=AnimatedImageMaterial(
        frames=green, loop_seconds=1.0, tessellation=1, projection_policy=AnimationProjection.OCCLUDABLE_WORLD)))
    scene.add(Billboard3D(anchor=(170.0, 60.0, 0.0), world_size=(30.0, 50.0), material=ImageMaterial(
        texture=red, tessellation=2)))
    scene.add(Text3D(position=(0.0, 0.0, 100.0), text="label", size=12.0, color=(255, 255, 255)))
    scene.add(Line3D(start=(-200.0, -200.0, 2.0), end=(200.0, 200.0, 2.0), color=(255, 0, 0), thickness=1.0))
    scene.add(Line3D(start=(-150.0, 150.0, 10.0), end=(150.0, -150.0, 70.0), color=(0, 255, 0), thickness=1.0))
    scene.add(Line3D(start=(-100.0, -100.0, 5.0), end=(100.0, 100.0, 5.0), color=(0, 0, 255), thickness=1.0,
                     render_layer=LineRenderLayer.UTILITY))
    scene.add(DrawStream3D(
        projection_policy=AnimationProjection.PERSISTENT_OVERLAY, frame_count=2, loop_seconds=1.0,
        frame_builder=stream_builder, anchor=(60.0, 0.0, 60.0), world_size=(40.0, 40.0)))
    scene.add(DrawStream3D(
        projection_policy=AnimationProjection.PREPROJECTED_BACKGROUND, frame_count=2, loop_seconds=1.0,
        frame_builder=stream_builder))
    return scene


def main(argv: Sequence[str] | None = None) -> int:
    """Print an output digest per world, so runs with different Julia thread counts can be compared."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--worlds", default="throne_room", help="comma-separated world names")
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--camera", default="37,35,1", help="yaw,pitch,zoom")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import dearcygui as dcg  # noqa: PLC0415

    from Animation.draw_in_window_3d_framework import Camera3D, CpuRenderer3D, FrameContext, Viewport  # noqa: PLC0415
    from Animation.ported_demos.julia_pipeline_backend import JuliaRenderPipeline  # noqa: PLC0415

    context = dcg.Context()
    backend = JuliaRenderPipeline(threads=args.threads)
    yaw, pitch, zoom = (float(value) for value in args.camera.split(","))
    for world in args.worlds.split(","):
        scene, avatar = load_world(world, context)
        frame = FrameContext(Camera3D(avatar.center, yaw, pitch, zoom), Viewport(900.0, 600.0))
        renderer = CpuRenderer3D()
        output = backend.run(renderer, renderer.collect_packets(scene, frame), frame)
        assert output is not None
        print(f"digest {world} {digest_output(output)}")
    print(f"julia_threads {backend.thread_count}")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    raise SystemExit(main())
