# Design

## Context

See [proposal.md](proposal.md) for the motivation. The relevant parts of the
current renderer pipeline are:

- **Mesh packets.** `TriangleMesh3D.collect` yields one polygon packet per
  triangle. Translucent triangles yield two packets, a front and a reversed back
  face.
  - The optional `edges: MeshEdgeStyle` yields one standalone `line` packet per
    unique mesh edge. These packets go through `prepare_line_occlusion`.
- **Projection.** `_project_packet` turns a polygon packet into a
  `ProjectedRenderEntry`. It clips camera-space points against the near plane,
  projects them, clips them to the viewport, and calls `clean_polygon`. The
  clipping can add vertices and `clean_polygon` can remove them, so the screen
  polygon's edges do not map one-to-one to the original triangle edges.
  - With Taichi projection, `ProjectedBatchItem.camera_points` are bitwise
    identical to Python's.
- **Ordering and drawing.** Entries are ordered by the sorter and wrapped as
  `PreparedDrawEntry`. `emit_entries` then walks them in order. A polygon's
  material outline is drawn as `DrawLine`s straight after its fill, without any
  occlusion test.
- **Town hill.** `add_rolling_hill` builds a `(x, y)` grid in which each cell is
  the two triangles `(c, c+1, n+1)` and `(c, n+1, n)`. It adds separate
  `Line3D` grid lines: major lines at thickness `-2`, minor lines at thickness
  `-1`. Those lines are about half of the town's 143 ms line-occlusion cost.

## Goals / Non-Goals

**Goals:**

- Edge styling that costs O(edges) per frame, with no edge × face tests.
- Identical output for scenes that do not use the feature.
- Deterministic results that are identical under Taichi projection.

**Non-Goals:**

- A DearCyGui per-edge triangle API, or using one when it is available.
- Edge styling for `Box3D`, `Polygon3D`, and billboards.
- Sharing edge ownership across different meshes.
- Changing how `Line3D` and `Polyline3D` are hidden.
- Detecting "feature edges" automatically from geometry, such as angle-based
  crease detection.

## Decisions

### 1. Per-triangle edge-class tags plus a class-to-style mapping

`TriangleMesh3D` gains two fields:

- `edge_classes`: one triple per triangle. The entry for edge `i` covers the
  edge from vertex `i` to vertex `(i+1) % 3`.
- `edge_styles`: a mapping from class name to `MeshEdgeStyle | None`.

A class mapped to `None` draws nothing. An edge whose tag is `None` behaves as
it does today and draws the material outline, if any.

Validation:

- Unknown class names are rejected.
- Two triangles that tag the same shared edge with different classes are
  rejected.
- Combining `edge_classes` with the legacy `edges=MeshEdgeStyle` world-line mode
  is rejected, because both would draw the same edges.

*Alternatives considered:*

- A bitmask of three edge flags per triangle. This cannot express major versus
  minor grid lines.
- One style object per edge. This repeats a style on every edge and makes hot
  reload edits noisy.
- Named classes keep the authoring readable, for example
  `{"major": thick, "minor": thin, "diagonal": None}`.

### 1a. `MeshEdgeStyle.face_attached` as a one-line migration

`MeshEdgeStyle` gains `face_attached: bool = False`. When a mesh has
`edges=style` and `style.face_attached` is true:

- `collect` does not emit standalone `line` packets.
- Every triangle edge is treated as tagged with an implicit class that maps to
  that style.

This reuses the same packet, ownership, and drawing path as
`edge_classes`, so there is a single implementation.

When `face_attached` is true, `edges` may be combined with neither
`edge_classes` nor the legacy world-line mode, so there is no ambiguity.

Existing worlds opt in by changing one definition, for example:

```python
ROCK_EDGES = MeshEdgeStyle(..., face_attached=True)
```

Worlds without edge lines need no change.

*Alternative considered:* asking each world to rebuild its meshes with
`edge_classes`. This was rejected because the cave rock builders are irregular
meshes where every edge has the same class, so tags would only add noise.

### 2. `TriangleMesh3D.from_quads` tags diagonals automatically

The constructor takes:

- quads `(a, b, c, d)`
- a class for each of the four sides
- the styles mapping
- `diagonal_class="diagonal"`

Each quad becomes the triangles `(a, b, c)` and `(a, c, d)`. The edge `a–c` is
tagged with the diagonal class.

This is the same split the town hill already uses, so the hill's terrain-support
triangles stay unchanged.

*Alternative considered:* recognising diagonals afterwards by finding coplanar
triangle pairs. This was rejected because a flat grid's real cell borders are
also shared by coplanar pairs, so it cannot tell them apart.

### 3. Edges travel with the polygon packet, not as separate packets

New frozen data types:

- `WorldRenderPacket.face_edges`: a tuple of `(edge_key, vertex_slot_a,
  vertex_slot_b, style)`.
- `ProjectedRenderEntry.edge_segments`: a tuple of `(edge_key, style, start,
  end)` in screen coordinates.

Both default to empty tuples, so existing entries, sorters, the Taichi broad
phase, and line occlusion are untouched.

- **Edge key.** The key is `(id(mesh), min(vertex), max(vertex))`. Both faces of
  a translucent front/back pair carry the same keys, so ownership naturally
  picks one of them.
- **Edges that draw nothing are left out.** Edges whose class maps to `None` are
  dropped at collect time and cost nothing later.

### 4. Edge segments come from the original edges, not the clipped polygon

Clipping and cleaning can change the screen polygon's vertices. So
`_project_packet` builds each edge segment from the face's camera-space points
for that edge's two vertex slots:

1. Near-clip the segment with `clip_line_near`.
2. Project both endpoints with `camera_to_screen`.
3. Clip to the viewport with `clip_line_to_viewport`.

This matches how `project_line` handles standalone lines. Segments that are
completely hidden are dropped.

This satisfies the clipping requirement automatically: lines along the cuts
made by the near plane and the viewport are never created, because they were
never original edges.

Under Taichi projection, the same Python code runs on
`accelerated_projection.camera_points`. Those points are bitwise identical to
Python's, so the output is identical too.

*Alternative considered:* tracking which original edge each clipped polygon edge
came from, through near clipping, viewport clipping, and `clean_polygon`. This
was rejected because it touches three clipping routines plus the Taichi kernel,
for no visible difference.

### 5. Ownership is resolved once per frame, after ordering

`emit_entries` already receives the final draw order. Before drawing, it makes
one pass over the prepared entries and records, for each edge key, the index of
the **last** entry that carries it. That entry is the owner.

Culled or fully clipped faces never become entries, so they can never own an
edge.

While drawing, after each polygon's fill:

- The polygon draws its untagged material-outline edges, as today.
- It then draws a `DrawLine` for each edge segment whose key it owns, in edge
  order `0→1`, `1→2`, `2→0`.

The ownership pass is O(total edge segments) with one dictionary write per
segment.

*Alternatives considered:*

- A fixed owner per edge, assigned at collect time. This fails when the owner is
  culled, and when the neighbour drawn later covers half of the stroke.
- Drawing both copies with half the alpha. This still doubles thick strokes and
  rounded caps.

### 6. Telemetry

The emission stage records two new counters:

- `styled_edge_segments`: candidate edge segments.
- `styled_edge_lines`: lines actually drawn.

Their time counts in the existing projection and emission stages. No new stage
is added, so profiling report formats stay compatible.

### 7. Town hill adopts styled edges by default

A new world switch, `HILL_GRID_STYLE_EDGES_ENABLED = True`, builds the hill with
`from_quads`:

- **Classes.** Each quad side is tagged `major` or `minor` using the existing
  `MAJOR_GRID_STEP` test, and diagonals use `None`.
- **Styles.** `major` and `minor` reuse `HILL_GRID_MAJOR_COLOR` and
  `HILL_GRID_MINOR_COLOR` at thicknesses `-2` and `-1`.
- **Fallback.** Setting the switch to `False` brings back the separate
  `Line3D` grid, for comparison.
- **No offset.** The old `+0.08` z-offset is no longer needed, because the edges
  are drawn with their face rather than tested against it.
- **Flags.** `HILL_TRIANGLE_OUTLINES_ENABLED` still takes priority for its
  outline-everything look. `effective_world_flags` reports the dependent value.

### 8. Town and cave accent edges opt in with `face_attached=True`

The complex cave and volcano cave set `face_attached=True` on `ROCK_EDGES`.
The town sets it on `ROOF_EDGES`, `BOULDER_EDGES`, and
`FLOATING_ISLAND_ROCK_EDGES`. `ROOF_EDGES` and `FLOATING_ISLAND_ROCK_EDGES` are
translucent, so the one-owner rule also removes their doubled-edge darkening.

Free-standing world lines stay standalone and keep using line occlusion: the
cave `Line3D` bridge lines, because there are only a few of them. `UTILITY`
lines such as the town's flat grid and border already skip occlusion. The other
worlds have their mesh edges switched off by default and are not changed; they
can opt in the same way later.

### 9. Wizard room floor battle grid

`open_room_hot_reload_world.py` gains these world settings:

- `FLOOR_GRID_ENABLED = True`
- `FLOOR_GRID_STEP`, which defaults to the existing `GRID_STEP`, 4.0
- `FLOOR_GRID_COLOR`

When the switch is on, the floor gets a battle grid of `UTILITY`-layer `Line3D`
lines, one per grid coordinate across the whole room, and the floor planes use
a copy of the floor material with `line_occluder=False`.

- **Why this works.** A non-occluding opaque polygon is a renderer *underlay*:
  underlays are drawn first, then `UTILITY` lines, then everything else. Nothing
  in the room sits below the floor, so walls, furniture, and the flush rug box
  cover the grid by draw order alone. The grid costs no extra polygons to sort
  and no line occlusion. This is the same mechanism as the town's flat grid.
- **Cell layout.** Lines sit on multiples of `FLOOR_GRID_STEP` from the world
  origin, plus the room's far borders at `WORLD_W` and `WORLD_H`.
- **Room dependency.** `effective_world_flags` reports
  `FLOOR_GRID_ENABLED` as `ROOM_ENABLED and FLOOR_GRID_ENABLED`, like the other
  room groups.
- **Unchanged.** The floor's fill colour, its `z=0`, the floor pieces, the rug
  box, and collisions stay the same.
- **Switch off.** With `FLOOR_GRID_ENABLED = False`, the current `GroundPlane3D`
  floor with the original `FLOOR_MATERIAL` comes back exactly, for comparison.

**Rejected during implementation: a `from_quads` floor.** The first version
built each floor piece as a face-attached `from_quads` patch. It was correct,
but at step 4 it added about 930 floor triangles to sorting: total rebuild time
went from about 124 ms to 428 ms at the measured view, and still to 224 ms at
step 8, well over the 25% budget. Face-attached mesh edges are for surfaces that
are not flat, such as the town hill, roofs, and rocks. A flat floor that nothing
goes beneath is better served by the underlay path.
### 10. `--legacy-mesh-edges` comparison switch

`CpuRenderer3D` gains a `legacy_mesh_edges: bool = False` option, exposed
through `DrawInWindow3D` and set by a `--legacy-mesh-edges` argument shared by
every profiling launcher.

When it is on, the renderer expands each packet's `face_edges`, before
projection, into standalone `WORLD`-layer line packets: one per unique edge key,
with the edge's style colour and thickness. These take exactly the path that
today's `MeshEdgeStyle` accent edges take, including line occlusion. Ownership
and edge-segment emission are skipped. Edges whose class maps to `None` are
still not drawn.

- **Same geometry.** The world, its classes, and its styles are unchanged, so a
  run with and without the switch differs only in the drawing method.
- **Comparable to today.** For the cave and town accent edges, legacy mode
  reproduces today's output. For the hill grid it matches the old `Line3D` grid
  except for the old `+0.08` z-offset. The flag
  `HILL_GRID_STYLE_EDGES_ENABLED=False` remains the exact old-grid comparison.
- **Telemetry.** The setting is recorded in the render-telemetry counters as
  `legacy_mesh_edges`, next to `styled_edge_segments` and `styled_edge_lines`,
  so exported reports and the profiling panel are labelled. Changing it
  requires a restart, like the Taichi options.
- **Taichi.** It combines with every Taichi option; the expanded lines go
  through the normal line path.

Alternatives considered:

- Only world flags plus **Reload world**. These need per-world edits, and the
  per-world flags change geometry as well as drawing (for example, the hill
  grid's z-offset).
- A runtime UI toggle. This is deferred; a launcher switch is enough for
  profiling and keeps the renderer configuration fixed for a run.

## Risks / Trade-offs

- **[Risk]** A face from a *different* object that is drawn later and shares
  the edge's screen position can still cover half of the stroke, for example a
  road polygon lying on the hill. → Mitigation: this is the same behaviour as
  today's material outlines. It is documented as a known limit. Authors can lift
  decorative overlays slightly.
- **[Risk]** Where the sorter falls back to an approximate order because of a
  cycle, an edge can show through exactly where its face's fill shows through.
  → Mitigation: this is no worse than the fill. No extra handling.
- **[Trade-off]** Each owned edge is still one `DrawLine` node, so the node count
  is similar to today's grid lines. → A future DearCyGui per-edge triangle API
  can reduce this. This design keeps edge data per face so that API can be
  adopted later.
- **[Risk]** `id(mesh)` keys are unstable across reloads. → They only need to be
  unique within one frame, and nothing persists them.
- **[Trade-off]** Edge segments are projected again from camera points instead
  of reusing the polygon's screen points. → This costs three `camera_to_screen`
  calls per styled face, which is small next to the removed line-occlusion cost.
  Reuse is possible later.

## Migration Plan

The feature is opt-in per mesh. Defaults change in four worlds, each behind a
world flag or edge-style setting that can be reverted with a hot reload:

- **Town:** `HILL_GRID_STYLE_EDGES_ENABLED`, and `face_attached` on
  `ROOF_EDGES`, `BOULDER_EDGES`, and `FLOATING_ISLAND_ROCK_EDGES`.
- **Complex cave and volcano cave:** `ROCK_EDGES.face_attached`.
- **Wizard room:** `FLOOR_GRID_ENABLED`.

To roll back, set the relevant flag or field back. To compare every world at
once without edits, launch with `--legacy-mesh-edges`.
