from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import dearcygui as dcg

from Animation.draw_in_window_3d_framework import (
    Box3D,
    Camera3D,
    CpuRenderer3D,
    FieldAssociation,
    FrameContext,
    MeshEdgeStyle,
    OutOfRangePolicy,
    ProjectionPipeline,
    ScalarFieldMaterial,
    Scene3D,
    SolidMaterial,
    TetrahedralMesh3D,
    TriangleMesh3D,
    Vec3,
    Viewport,
    cross,
    dot,
    subtract,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def load_demo_15():
    source = REPO_ROOT / "Animation" / "ported_demos" / "15_engineering_mesh_roofs.py"
    spec = importlib.util.spec_from_file_location("framework_demo_15_test", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def make_frame() -> FrameContext:
    return FrameContext(
        camera=Camera3D(target=(0.0, 0.0, 0.0), yaw_deg=0.0, pitch_deg=0.0, zoom=1.0, near_plane=1.0),
        viewport=Viewport(240.0, 180.0),
    )


def simple_color_map(amount: float) -> tuple[int, int, int]:
    return int(round(amount * 100.0)), 10, 20


def face_normal(points: tuple[Vec3, Vec3, Vec3]) -> Vec3:
    return cross(subtract(points[1], points[0]), subtract(points[2], points[0]))


def test_tetrahedral_mesh_extracts_only_deduplicated_exterior_faces() -> None:
    mesh = TetrahedralMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0)),
        cells=((0, 1, 2, 3), (1, 2, 3, 4)),
        material=SolidMaterial(fill=(120, 140, 160)),
    )

    exterior = mesh.exterior_faces()
    exterior_keys = {tuple(sorted(face.indices)) for face in exterior}

    assert len(exterior) == 6
    assert (1, 2, 3) not in exterior_keys
    assert {face.source_id for face in exterior} == {0, 1}


def test_tetrahedral_exterior_faces_are_wound_away_from_opposite_vertex() -> None:
    mesh = TetrahedralMesh3D(
        vertices=((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        cells=((0, 1, 2, 3),),
        material=SolidMaterial(fill=(120, 140, 160)),
    )

    for face in mesh.exterior_faces():
        cell = mesh.cells[face.source_id]
        opposite_index = next(vertex_index for vertex_index in cell if vertex_index not in face.indices)
        points = tuple(mesh.vertices[index] for index in face.indices)
        toward_opposite = subtract(mesh.vertices[opposite_index], points[0])

        assert dot(face_normal(points), toward_opposite) < 0.0


def test_triangle_mesh_scalar_material_clamps_values_and_preserves_source_ids() -> None:
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0)),
        triangles=((0, 1, 2), (1, 3, 2)),
        source_ids=(0, 1),
        material=ScalarFieldMaterial(
            values=(0.25, 2.0),
            association=FieldAssociation.CELL,
            color_map=simple_color_map,
            value_range=(0.0, 1.0),
        ),
    )

    packets = [packet for packet in mesh.collect(make_frame()) if packet.kind == "polygon"]

    assert [packet.source_id for packet in packets] == [0, 1]
    assert [packet.material.fill for packet in packets] == [(25, 10, 20), (100, 10, 20)]


def test_scalar_material_transparent_out_of_range_skips_triangle() -> None:
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        material=ScalarFieldMaterial(
            values=(5.0,),
            value_range=(0.0, 1.0),
            out_of_range=OutOfRangePolicy.TRANSPARENT,
        ),
    )

    assert list(mesh.collect(make_frame())) == []


def test_tetrahedral_mesh_reuses_exterior_cache_for_vertex_and_material_updates() -> None:
    mesh = TetrahedralMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        cells=((0, 1, 2, 3),),
        material=SolidMaterial(fill=(120, 140, 160)),
    )
    first_exterior = mesh.exterior_faces()

    mesh.update_object(vertices=((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 2.0, 0.0), (0.0, 0.0, 2.0)))
    mesh.update_object(material=SolidMaterial(fill=(200, 80, 60)))

    assert mesh.exterior_faces() is first_exterior


def test_tetrahedral_mesh_invalidates_exterior_cache_on_topology_update() -> None:
    mesh = TetrahedralMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0)),
        cells=((0, 1, 2, 3),),
        material=SolidMaterial(fill=(120, 140, 160)),
    )
    first_exterior = mesh.exterior_faces()

    mesh.update_object(cells=((0, 1, 2, 3), (1, 2, 3, 4)))

    assert mesh.exterior_faces() is not first_exterior
    assert len(mesh.exterior_faces()) == 6


def test_degenerate_tetrahedra_are_ignored_and_inverted_cells_still_orient_outward() -> None:
    mesh = TetrahedralMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        cells=((0, 0, 1, 2), (0, 2, 1, 3)),
        material=SolidMaterial(fill=(120, 140, 160)),
    )

    exterior = mesh.exterior_faces()

    assert len(exterior) == 4
    assert {face.source_id for face in exterior} == {1}
    for face in exterior:
        cell = mesh.cells[face.source_id]
        opposite_index = next(vertex_index for vertex_index in cell if vertex_index not in face.indices)
        points = tuple(mesh.vertices[index] for index in face.indices)
        assert dot(face_normal(points), subtract(mesh.vertices[opposite_index], points[0])) < 0.0


def test_projected_mesh_triangle_preserves_source_id() -> None:
    mesh = TriangleMesh3D(
        vertices=((-10.0, -10.0, 0.0), (10.0, -10.0, 0.0), (0.0, 10.0, 0.0)),
        triangles=((0, 1, 2),),
        source_ids=(42,),
        material=SolidMaterial(fill=(120, 140, 160)),
        cull_back_faces=False,
    )
    frame = make_frame()
    packet = next(packet for packet in mesh.collect(frame) if packet.kind == "polygon")

    entry = CpuRenderer3D()._project_packet(packet, 0, frame, ProjectionPipeline(frame.camera, frame.viewport))

    assert entry is not None
    assert entry.source_id == 42


def test_mesh_edges_emit_optional_line_packets() -> None:
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        material=SolidMaterial(fill=(120, 140, 160)),
        edges=MeshEdgeStyle(color=(10, 20, 30), thickness=-2.0),
    )

    packets = list(mesh.collect(make_frame()))

    assert [packet.kind for packet in packets].count("polygon") == 1
    assert [packet.kind for packet in packets].count("line") == 3


def test_mesh_edges_emit_shared_indexed_edge_once() -> None:
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0)),
        triangles=((0, 1, 2), (1, 3, 2)),
        material=SolidMaterial(fill=(120, 140, 160)),
        edges=MeshEdgeStyle(color=(10, 20, 30, 155), thickness=-1.0),
    )

    line_packets = [packet for packet in mesh.collect(make_frame()) if packet.kind == "line"]
    edge_keys = {
        frozenset(packet.points)
        for packet in line_packets
    }

    assert len(line_packets) == 5
    assert len(edge_keys) == 5


def test_translucent_mesh_material_emits_double_sided_triangles() -> None:
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        material=SolidMaterial(fill=(120, 140, 160, 100)),
    )

    packets = [packet for packet in mesh.collect(make_frame()) if packet.kind == "polygon"]

    assert len(packets) == 2
    assert packets[1].points == tuple(reversed(packets[0].points))
    assert all(packet.cull_back_face is False for packet in packets)


def test_translucent_box_emits_each_face_once_without_backface_culling() -> None:
    for fill in ((255, 180, 80, 100), (255, 180, 80)):
        box = Box3D(center=(0, 0, 0), size=(20, 20, 20), material=SolidMaterial(fill=fill))
        packets = tuple(box.collect(make_frame()))
        assert len(packets) == 6
        assert all(packet.cull_back_face is (len(fill) == 3) for packet in packets)
        assert len({packet.points for packet in packets}) == 6
        if len(fill) == 4:
            frame = FrameContext(Camera3D((0, 0, 10), 0, 0, 64, near_plane=0.1), Viewport(800, 600))
            assert 0 < frame.eye[2] < 20
            entries, _ = CpuRenderer3D().project_packets(packets, frame)
            assert entries, "A camera inside a translucent box must still see its faces"


def test_tetrahedral_fixture_renders_only_exterior_faces_with_pickable_source_ids() -> None:
    scene = Scene3D()
    mesh = TetrahedralMesh3D(
        vertices=((-8.0, -8.0, 0.0), (8.0, -8.0, 0.0), (-8.0, 8.0, 0.0), (-8.0, -8.0, 16.0), (8.0, 8.0, 16.0)),
        cells=((0, 1, 2, 3), (1, 2, 3, 4)),
        material=ScalarFieldMaterial(values=(0.0, 1.0), color_map=simple_color_map, value_range=(0.0, 1.0), shaded=False),
        cull_back_faces=False,
    )
    handle = scene.add(mesh)
    frame = make_frame()
    renderer = CpuRenderer3D()
    entries = []
    for stable_index, packet in enumerate(renderer._collect_packets(scene, frame)):
        entry = renderer._project_packet(packet, stable_index, frame, ProjectionPipeline(frame.camera, frame.viewport))
        if entry is not None:
            entries.append(entry)

    assert scene.object_count == 1
    assert scene.get(handle) is mesh
    assert len(entries) == 6
    assert {entry.source_id for entry in entries} == {0, 1}
    assert {entry.material.fill for entry in entries} == {(0, 10, 20), (100, 10, 20)}


def test_scene_update_object_replaces_mesh_fields_without_adding_scene_objects() -> None:
    scene = Scene3D()
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        material=SolidMaterial(fill=(120, 140, 160)),
    )
    handle = scene.add(mesh)

    scene.update_object(handle, material=SolidMaterial(fill=(200, 80, 60)))

    assert scene.object_count == 1
    assert mesh.material.fill == (200, 80, 60)


def test_mesh_render_creates_draw_triangles_from_one_retained_scene_object() -> None:
    context = dcg.Context()
    layer = dcg.DrawingList(context)
    scene = Scene3D()
    scene.add(
        TriangleMesh3D(
            vertices=((-10.0, -10.0, 0.0), (10.0, -10.0, 0.0), (0.0, 10.0, 0.0), (20.0, 10.0, 0.0)),
            triangles=((0, 1, 2), (1, 3, 2)),
            material=SolidMaterial(fill=(120, 140, 160)),
            cull_back_faces=False,
        )
    )
    frame = make_frame()

    stats = CpuRenderer3D().render(context, layer, scene, frame.camera, frame.viewport)

    assert scene.object_count == 1
    assert stats.packet_count == 2
    assert [type(child).__name__ for child in layer.children].count("DrawTriangle") == 2


def test_triangle_outline_uses_independent_line_primitives() -> None:
    context = dcg.Context()
    layer = dcg.DrawingList(context)
    scene = Scene3D()
    scene.add(
        TriangleMesh3D(
            vertices=((0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (10.0, 0.01, 0.0)),
            triangles=((0, 1, 2),),
            material=SolidMaterial(fill=(120, 140, 160), outline=(10, 20, 30)),
            cull_back_faces=False,
        )
    )
    frame = make_frame()

    stats = CpuRenderer3D().render(context, layer, scene, frame.camera, frame.viewport)

    assert [type(child).__name__ for child in layer.children] == [
        "DrawRect",
        "DrawTriangle",
        "DrawLine",
        "DrawLine",
        "DrawLine",
    ]
    assert stats.emitted_count == 5


def test_demo_15_builds_varied_mesh_roofs() -> None:
    demo = load_demo_15()
    scene = demo.build_scene()
    roof_meshes = [item for item in scene.iter_visible() if isinstance(item, TriangleMesh3D) and item.edges is not None]
    building_top_z = {
        item.center[2] + item.size[2]
        for item in scene.iter_visible()
        if isinstance(item, Box3D)
    }
    triangle_counts = {len(mesh.triangles) for mesh in roof_meshes}

    assert len(roof_meshes) == 5
    assert len(triangle_counts) >= 3
    assert all(min(vertex[2] for vertex in mesh.vertices) in building_top_z for mesh in roof_meshes)

def _grid_quads(material: SolidMaterial | None = None, **kwargs) -> TriangleMesh3D:
    """Two side-by-side 20x20 quads sharing the x=20 side."""
    return TriangleMesh3D.from_quads(
        ((0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0), (40.0, 0.0, 0.0), (40.0, 20.0, 0.0)),
        ((0, 1, 2, 3), (1, 4, 5, 2)),
        material or SolidMaterial(fill=(100, 110, 120)),
        quad_edge_classes=(("grid",) * 4, ("grid",) * 4),
        edge_styles={"grid": MeshEdgeStyle(color=(10, 20, 30), thickness=-2.0)},
        cull_back_faces=False,
        **kwargs,
    )


def _render(scene: Scene3D, renderer: CpuRenderer3D | None = None):
    context = dcg.Context()
    layer = dcg.DrawingList(context)
    frame = make_frame()
    stats = (renderer or CpuRenderer3D()).render(context, layer, scene, frame.camera, frame.viewport)
    return stats, [type(child).__name__ for child in layer.children]


def test_from_quads_splits_on_the_ac_diagonal_and_classifies_sides() -> None:
    mesh = _grid_quads()

    assert mesh.triangles == ((0, 1, 2), (0, 2, 3), (1, 4, 5), (1, 5, 2))
    assert mesh.edge_classes == (
        ("grid", "grid", "diagonal"), ("diagonal", "grid", "grid"),
        ("grid", "grid", "diagonal"), ("diagonal", "grid", "grid"),
    )
    assert mesh.edge_styles["diagonal"] is None


def test_edge_classes_are_validated_with_actionable_errors() -> None:
    vertices = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0))
    style = {"a": MeshEdgeStyle(color=(1, 2, 3)), "b": None}
    material = SolidMaterial(fill=(1, 2, 3))
    cases = (
        ({"edge_classes": (("a", "a", "a"),), "edges": MeshEdgeStyle(color=(1, 2, 3))}, "edges"),
        ({"edge_classes": (("a", "a", "a"), ("a", "a", "a"))}, "one triple per triangle"),
        ({"edge_classes": (("a", "a"),)}, "three"),
        ({"edge_classes": (("a", "a", "missing"),)}, "missing"),
    )
    for kwargs, message in cases:
        try:
            TriangleMesh3D(vertices=vertices, triangles=((0, 1, 2),), material=material, edge_styles=style, **kwargs)
        except ValueError as error:
            assert message in str(error)
        else:
            raise AssertionError(f"{kwargs} should be rejected")
    try:
        TriangleMesh3D(
            vertices=vertices, triangles=((0, 1, 2), (1, 3, 2)), material=material,
            edge_classes=(("a", "a", "a"), ("a", "a", "b")), edge_styles=style,
        )
    except ValueError as error:
        assert "(1, 2)" in str(error)
    else:
        raise AssertionError("Conflicting classes on a shared edge should be rejected")


def test_edge_classed_mesh_attaches_edges_to_faces_instead_of_line_packets() -> None:
    packets = list(_grid_quads().collect(make_frame()))

    assert [packet.kind for packet in packets] == ["polygon"] * 4
    keys = [edge[0] for packet in packets for edge in packet.face_edges]
    assert len(keys) == 8
    assert len(set(keys)) == 7, "The shared x=20 side is attached to both faces under one key"
    assert all(packet.material.outline is None for packet in packets)


def test_translucent_twin_carries_the_same_edge_keys_with_remapped_slots() -> None:
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        material=SolidMaterial(fill=(100, 110, 120, 90)),
        edges=MeshEdgeStyle(color=(1, 2, 3), face_attached=True),
    )

    front, back = list(mesh.collect(make_frame()))

    assert {edge[0] for edge in front.face_edges} == {edge[0] for edge in back.face_edges}
    for (key, a, b, _style), (back_key, back_a, back_b, _back_style) in zip(front.face_edges, back.face_edges):
        assert key == back_key
        assert {front.points[a], front.points[b]} == {back.points[back_a], back.points[back_b]}


def test_shared_styled_edge_is_drawn_once_without_line_occlusion() -> None:
    scene = Scene3D()
    scene.add(_grid_quads())
    renderer = CpuRenderer3D()

    stats, children = _render(scene, renderer)

    assert children.count("DrawTriangle") == 4
    assert children.count("DrawLine") == 7
    assert stats.styled_edge_segments == 8
    assert stats.styled_edge_lines == 7
    assert stats.legacy_mesh_edges is False
    assert stats.emitted_count == 1 + 4 + 7
    # Each line follows a face it belongs to, so painter order hides it.
    assert children[1] == "DrawTriangle"


def test_styled_edge_is_owned_by_the_last_face_drawn() -> None:
    scene = Scene3D()
    scene.add(_grid_quads())
    renderer = CpuRenderer3D()
    frame = make_frame()
    entries, _ = renderer.project_packets(renderer.collect_packets(scene, frame), frame)
    shared = {segment[0] for entry in entries for segment in entry.edge_segments}
    assert len(shared) == 7

    context = dcg.Context()
    layer = dcg.DrawingList(context)
    prepared = renderer.prepare_line_occlusion(entries, (), frame)
    renderer.emit_entries(context, layer, scene, frame, prepared)
    names = [type(child).__name__ for child in layer.children]
    # Entry 0 (lower-left triangle) owns only its bottom side: the 0-2 diagonal is
    # hidden and the shared x=20 side belongs to the later triangle (1, 5, 2).
    first_lines = names[names.index("DrawTriangle") + 1:names.index("DrawTriangle", names.index("DrawTriangle") + 1)]
    assert first_lines == ["DrawLine"]
    assert renderer.last_styled_edge_lines == 7


def test_back_face_culled_neighbour_leaves_the_silhouette_edge_to_the_visible_face() -> None:
    mesh = TriangleMesh3D(
        vertices=((0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (0.0, 20.0, 0.0), (20.0, 20.0, 0.0)),
        # The second triangle faces away from the overhead camera and is culled.
        triangles=((0, 1, 2), (1, 2, 3)),
        material=SolidMaterial(fill=(100, 110, 120), outline=None),
        edges=MeshEdgeStyle(color=(1, 2, 3), face_attached=True),
        cull_back_faces=True,
    )
    scene = Scene3D()
    scene.add(mesh)

    stats, children = _render(scene)

    assert children.count("DrawTriangle") == 1
    assert children.count("DrawLine") == 3
    assert stats.styled_edge_lines == 3


def test_near_plane_cut_never_draws_an_edge_along_the_cut() -> None:
    # A vertical wall rising through the overhead camera: the near plane cuts it.
    mesh = TriangleMesh3D.from_quads(
        ((10.0, -20.0, 0.0), (10.0, 20.0, 0.0), (10.0, 20.0, 400.0), (10.0, -20.0, 400.0)),
        ((0, 1, 2, 3),),
        SolidMaterial(fill=(100, 110, 120)),
        quad_edge_classes=(("bottom", "side", "top", "side"),),
        edge_styles={
            "bottom": MeshEdgeStyle(color=(1, 2, 3)),
            "side": MeshEdgeStyle(color=(4, 5, 6)),
            "top": MeshEdgeStyle(color=(7, 8, 9)),
        },
        cull_back_faces=False,
    )
    scene = Scene3D()
    scene.add(mesh)
    renderer = CpuRenderer3D()
    frame = make_frame()
    entries, _ = renderer.project_packets(renderer.collect_packets(scene, frame), frame)

    segments = [segment for entry in entries for segment in entry.edge_segments]
    assert entries and segments
    top_key = (id(mesh), 2, 3)
    assert top_key not in {segment[0] for segment in segments}, "The top edge is behind the near plane"
    assert {segment[1].color for segment in segments} <= {(1, 2, 3), (4, 5, 6)}


def test_legacy_mesh_edges_restore_world_line_packets_once_per_edge() -> None:
    scene = Scene3D()
    scene.add(_grid_quads())
    frame = make_frame()
    renderer = CpuRenderer3D(legacy_mesh_edges=True)

    packets = renderer.collect_packets(scene, frame)

    assert [packet.kind for packet in packets].count("polygon") == 4
    lines = [packet for packet in packets if packet.kind == "line"]
    assert len(lines) == 7
    assert all(packet.material.line_occluder is False for packet in lines)
    stats, children = _render(scene, renderer)
    assert stats.legacy_mesh_edges is True
    assert stats.styled_edge_lines == 0
    assert children.count("DrawLine") == 7


def test_box_in_front_of_a_styled_edge_is_drawn_after_the_edge_line() -> None:
    scene = Scene3D()
    scene.add(_grid_quads())
    scene.add(Box3D(center=(20.0, 10.0, 0.5), size=(6.0, 6.0, 6.0), material=SolidMaterial(fill=(200, 0, 0), outline=None)))
    renderer = CpuRenderer3D()
    frame = make_frame()
    entries, _ = renderer.project_packets(renderer.collect_packets(scene, frame), frame)
    polygons = tuple(entry for entry in entries if entry.kind == "polygon")
    assert all(not draw.line_segments for draw in renderer.prepare_line_occlusion(entries, polygons, frame))

    stats, children = _render(scene, renderer)

    assert stats.styled_edge_lines == 7
    last_line = max(index for index, name in enumerate(children) if name == "DrawLine")
    assert children.count("DrawQuad") == 3
    assert last_line < children.index("DrawQuad"), "The box covers the shared edge by painter order"


def test_legacy_face_attached_accent_matches_the_plain_world_line_style() -> None:
    def build(face_attached: bool) -> Scene3D:
        scene = Scene3D()
        scene.add(TriangleMesh3D(
            vertices=((0.0, 0.0, 0.0), (8.0, 0.0, 0.0), (8.0, 8.0, 0.0), (0.0, 8.0, 0.0)),
            triangles=((0, 1, 2), (0, 2, 3)),
            material=SolidMaterial(fill=(100, 110, 120), outline=None),
            edges=MeshEdgeStyle(color=(1, 2, 3), thickness=-2.0, face_attached=face_attached),
        ))
        return scene

    def lines(scene: Scene3D, renderer: CpuRenderer3D) -> list[tuple]:
        return sorted(
            (packet.points, repr(packet.material), packet.line_render_layer.value)
            for packet in renderer.collect_packets(scene, make_frame()) if packet.kind == "line"
        )

    legacy = lines(build(True), CpuRenderer3D(legacy_mesh_edges=True))
    assert legacy and legacy == lines(build(False), CpuRenderer3D())
