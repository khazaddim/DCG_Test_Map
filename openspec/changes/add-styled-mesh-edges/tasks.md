# Tasks

## 1. Edge data model and validation

- [x] 1.1 Add `face_attached: bool = False` to `MeshEdgeStyle`. Add the `edge_classes` and `edge_styles` fields to `TriangleMesh3D`, with validation in `__post_init__` and `update_object`:
  - unknown classes are rejected
  - a shared edge tagged with conflicting classes is rejected
  - `edge_classes` combined with world-line `edges` is rejected
  - a wrong `edge_classes` length is rejected

  Verify with new unit tests in `tests/test_draw_in_window_3d_milestone5.py`. They must assert that each error names the offending class or edge.
- [x] 1.2 Add `TriangleMesh3D.from_quads(vertices, quads, quad_edge_classes, edge_styles, diagonal_class="diagonal", ...)`. It splits each quad `(a, b, c, d)` into `(a, b, c)` and `(a, c, d)`, and tags `a–c` with the diagonal class. Verify with a unit test: one quad gives two triangles, its outer edges keep their classes, and the inner edge has the diagonal class.
- [x] 1.3 Add `WorldRenderPacket.face_edges` and `ProjectedRenderEntry.edge_segments`. Both default to empty tuples. Make `TriangleMesh3D.collect` attach face edges for tagged edges and for `face_attached` accent styles.
  - Edges whose class maps to `None` are dropped.
  - Translucent front/back packets carry the same edge keys.
  - `face_attached` styles emit no standalone `line` packets.

  Verify with unit tests on the collected packets.

## 2. Projection of edge segments

- [x] 2.1 In `CpuRenderer3D._project_packet`, build edge segments for each polygon packet that has `face_edges`, from that face's camera-space points: near-clip with `clip_line_near`, project with `camera_to_screen`, then clip with `clip_line_to_viewport`. Hidden segments are dropped. Verify with unit tests:
  - a triangle crossing the near plane produces only the visible parts of its original edges, with no segment along the near-plane cut
  - a triangle crossing the viewport edge produces segments clipped to the viewport, with no segment along the viewport cut
- [x] 2.2 Use `ProjectedBatchItem.camera_points` for edge segments when Taichi projection is active. Verify that a parity test in `tests/test_taichi_stage_backends.py` (skipped without Taichi) renders a styled-edge mesh over several camera views and finds bitwise-identical `edge_segments` from Python and Taichi projection.

## 3. Ownership and emission

- [x] 3.1 In `emit_entries`, before drawing, resolve each edge key's owner as the last prepared entry that carries it. After each polygon's fill and its untagged material-outline lines, draw a `DrawLine` for each owned segment in edge order. Verify with unit tests:
  - a translucent shared edge is drawn exactly once
  - reversing the order of the two adjacent entries moves the edge's `DrawLine` to just after the other face
  - a mesh with a culled neighbour still draws the silhouette edge after the visible face
- [x] 3.2 Confirm that styled edges never reach line occlusion. Verify with a test that a scene whose grid is drawn only with styled edges has no line segments in `prepare_line_occlusion`'s results for that mesh. Another test must place a box in front of a styled edge and assert that the edge's `DrawLine` is drawn before the box's faces.
- [x] 3.3 Add the `styled_edge_segments` and `styled_edge_lines` counters to render telemetry. Verify that the profiling tests in `tests/test_draw_in_window_3d_profiling.py` (with the open-room test deselected) still pass and that a new assertion sees non-zero counters for a styled mesh.
- [x] 3.4 Verify that output is unchanged for scenes without styled edges: the existing milestone 3, 4, 5, and 5.5 tests and the Taichi tests pass. The only exceptions are the known pre-existing failures:
  - `test_demo_11_marks_road_and_water_surfaces_as_non_occluding_decoration`
  - `test_reloading_wall_switches_replaces_geometry_collisions_and_flag_snapshot`

## 4. Town hill grid

- [x] 4.1 Add `HILL_GRID_STYLE_EDGES_ENABLED = True` to `town_hot_reload_world.py`. When it is on, build the hill with `from_quads`:
  - Classes: `major` and `minor` from the existing `MAJOR_GRID_STEP` test, styled with the existing colours and thicknesses. Diagonals use `None`.
  - Skip the separate `Line3D` hill grid.
  - Keep the terrain-support triangles unchanged.
  - Report the flag in `effective_world_flags`. `HILL_TRIANGLE_OUTLINES_ENABLED` still takes priority.

  Verify that the town world tests pass and that the hill's terrain surface triangles equal the previous ones.
- [x] 4.2 Measure town line occlusion with the flag on and off at the camera views used in this proposal. Record the numbers in the README's world-feature section. Verify that line occlusion with the flag on is at least 50% lower than with it off.

## 5. Town and cave accent edges

- [x] 5.1 Set `face_attached=True` on `ROCK_EDGES` in `complex_cave_hot_reload_world.py` and `volcano_cave_hot_reload_world.py`. Verify that the complex cave and volcano cave world tests pass, and that at the measured view the line-occlusion stage processes only free-standing `Line3D` entries (complex-cave water ripples, volcano bridge stripes). Note: rock edges are off by default (`MESH_EDGES_ENABLED = False`), so default cave frames only benefit once those lines are converted (see the workflow follow-up).
- [x] 5.2 Set `face_attached=True` on `ROOF_EDGES`, `BOULDER_EDGES`, and `FLOATING_ISLAND_ROCK_EDGES` in `town_hot_reload_world.py`. Verify that the town world tests pass, that each translucent roof edge is drawn once, and that with 4.1 also on, the town's line-occlusion stage has no `WORLD`-layer lines left at the measured view.
- [x] 5.3 Measure line occlusion and total frame time for the town and both caves, before and after, at the same view. Use `--legacy-mesh-edges` (group 7) for the "before" runs. Record the results in `TAICHI_DEMO_MODES.md` or the README's world sections. Verify that the documented line-occlusion times drop from about 143 ms (town), 346 ms and 2,448 ms (caves).

## 6. Wizard room floor grid

- [x] 6.1 Add `FLOOR_GRID_ENABLED = True`, `FLOOR_GRID_STEP` (default `GRID_STEP`), and `FLOOR_GRID_COLOR` to `open_room_hot_reload_world.py`.
  - When the grid is on, add full-room `UTILITY`-layer `Line3D` grid lines on multiples of the step plus the far room borders, and give the floor planes a copy of `FLOOR_MATERIAL` with `line_occluder=False` so they are drawn as underlays.
  - Report `FLOOR_GRID_ENABLED` in `effective_world_flags`, gated on `ROOM_ENABLED`.
  - The `from_quads` floor in the original plan was implemented, measured (124 ms ? 428 ms at step 4, 224 ms at step 8), and rejected; see design decision 9.

  Verify with a test that the grid lines cover the room on the step, all use the `UTILITY` layer, and the floor planes are non-occluding.
- [x] 6.2 Verify that `FLOOR_GRID_ENABLED = False` restores the current `GroundPlane3D` floor exactly: no grid lines, the original `FLOOR_MATERIAL`, and the same object count minus the grid lines.
- [x] 6.3 Profile the wizard room with the grid on and off and record the frame-time change in the README's Wizard Room section.
  - If total frame time rises by more than 25%, coarsen the default `FLOOR_GRID_STEP` until it does not, and document the chosen value.
  - Verify that the recorded numbers and final default are in the README.

## 7. `--legacy-mesh-edges` comparison switch

- [x] 7.1 Add `legacy_mesh_edges: bool = False` to `CpuRenderer3D` and pass it through `DrawInWindow3D`. When it is on, expand each packet's `face_edges` before projection into standalone `WORLD`-layer line packets, one per unique edge key, with the edge's style. Skip ownership and edge-segment emission. Verify with unit tests:
  - a styled mesh in legacy mode produces line entries that reach `prepare_line_occlusion`, and no edge segments
  - edges whose class maps to `None` produce no line in either mode
  - a `face_attached` accent mesh in legacy mode produces the same line packets as the same style without `face_attached`
- [x] 7.2 Add `--legacy-mesh-edges` to the shared profiling-launcher arguments so every launcher accepts it, alone and combined with each Taichi option. Record it in the render-telemetry counters as `legacy_mesh_edges`. Verify with launcher-argument tests that it parses and reaches the renderer, and with a telemetry test that it appears in an exported report's counters and the profiling panel.
- [x] 7.3 Document the switch, with an example command, in the README's profiling section and `TAICHI_DEMO_MODES.md`. Verify that the documented command runs.

## 8. Documentation and integration

- [x] 8.1 Document `edge_classes`, `edge_styles`, `from_quads`, `MeshEdgeStyle.face_attached`, and the `legacy_mesh_edges` option, including the ownership rule and the half-stroke caveat, in `HIGH_LEVEL_DESIGN.md` and `.github/skills/scene-class-documentation/SKILL.md`. Verify that the documented example snippet runs.
- [x] 8.2 Run the integration check: the town, complex cave, volcano cave, and wizard room profiling launchers each build headlessly and render one profiled frame in three modes: Python projection, `--taichi-projection --taichi-broad-phase`, and `--legacy-mesh-edges`. Verify that all twelve runs complete and that the Taichi runs pass the parity test from 2.2.

## Workflow follow-up

- A later change can add a DearCyGui per-edge triangle API in the fork and use it for owned edges when it is available.
- Convert the complex-cave water ripples and volcano bridge stripes into face-attached edges of their water and deck meshes, so the default cave frames also skip line occlusion.
