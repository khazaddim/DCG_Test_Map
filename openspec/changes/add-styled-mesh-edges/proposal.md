# Proposal

## Why

Grid lines and mesh accent edges are currently drawn as standalone world lines.
Every frame, each line is cut against every face, and this line-occlusion pass
takes about 140 ms in the town world (335 lines against 231 faces). It grows
with lines × faces, which is not viable for a tabletop grid over large terrain.

Face outlines avoid that cost, because they are drawn straight after their face
and painter ordering hides them. However, an outline is all-or-nothing per
material, so it causes two problems:

- Every triangle draws all three edges, so the diagonals inside grid squares
  appear.
- Shared edges are drawn twice, which makes translucent edges look like dark
  shadows.

A tabletop game needs fine control: thick major grid lines, thin minor lines,
and no diagonals. That control has to be possible without the occlusion pass
and with the stock DearCyGui primitives.

## What Changes

- **Edge classes on triangle meshes.** Each triangle edge of a triangle mesh can
  be tagged with an edge class. Each class maps to its own colour and thickness,
  or to no line at all.
  - Untagged edges keep today's behaviour.
- **Building from quads.** Mesh builders can author triangle meshes from quads,
  for example terrain grid cells. The framework splits each quad into two
  triangles and tags the edge it adds as a diagonal. The four sides of each quad
  keep the classes the author gave them.
- **Face-attached drawing.** Styled edges are drawn immediately after their
  owning face, in the face's back-to-front order. They never enter the
  line-occlusion pass.
- **One owner per shared edge.** An edge shared by two faces is drawn once per
  frame. The owner is the visible adjacent face that is drawn later, so the
  neighbour's fill cannot cover half of the stroke and a culled face cannot hide
  the edge.
- **Clipped faces.** When the near plane or the viewport clips a face, its
  original edges are still drawn, clipped to the visible part. Edges created by
  the clipping itself get no line.
- **One-line opt-in for existing accent edges.** `MeshEdgeStyle` gains a
  face-attached switch. When it is on, a mesh's existing `edges=` accent lines
  are drawn as face-attached styled edges instead of standalone world lines.
  Existing worlds switch by changing one style definition, with no geometry
  rewrite.
- **Town demo.** The town's rolling hill gets an option to draw its major and
  minor grid lines as styled mesh edges, with the diagonals hidden. This
  replaces its separate grid lines.
- **Town accent edges.** The town's roof, boulder, and floating-island rock
  edges switch to face-attached drawing. They account for about 75 ms of the
  town's 143 ms line-occlusion cost, roughly as much as the hill grid.
- **Cave demos.** The complex cave and volcano cave rock edges switch to
  face-attached drawing. At one measured view their line-occlusion cost is
  346 ms and 2,448 ms.
- **Comparison switch.** The profiling launchers gain `--legacy-mesh-edges`.
  It makes the renderer draw every styled and face-attached edge the old way, as
  standalone world lines that go through line occlusion, with the same colours
  and thicknesses. The same world can then be profiled both ways with no world
  edits, and the difference is purely the drawing method.
- **Wizard room.** The open-room world (`open_room_hot_reload_world.py`) gets a
  tabletop battle grid on its floor, controlled by a world switch. The grid is
  drawn as `UTILITY` lines over a non-occluding (underlay) floor, the same
  mechanism as the town's flat grid. Furniture, walls, and the rug hide the
  grid through draw order, with no extra polygons and no line-occlusion work.
  A `from_quads` floor was tried first and rejected because the extra floor
  triangles made sorting too slow.
  - It is profiled with its own launcher,
    `wizard_room_hot_reload_profiling.py`, which already exists.
- Worlds without edge lines are not changed.
- **Documentation.** The new edge behaviour and its measured line-occlusion
  savings are documented.

Nothing is removed. Existing material outlines, `MeshEdgeStyle` accent edges
drawn as world lines, `Line3D`, and `Polyline3D` keep their current behaviour.
Changes to the DearCyGui per-edge triangle API are out of scope.

## Capabilities

### New Capabilities

- `mesh-edge-styling`: per-edge visual classes for triangle meshes, built from
  triangles or from quads. They are drawn attached to their face, with one owner
  per shared edge, correct handling of clipped faces, and no line-occlusion
  pass.

### Modified Capabilities

None.

## Impact

- `Animation/draw_in_window_3d_framework/objects.py`:
  - triangle mesh edge-class tags and class-to-style mapping
  - a constructor that builds a mesh from quads
  - packets carry edge descriptors
- `Animation/draw_in_window_3d_framework/scene.py`: render packets and projected
  entries carry their edge data.
- `Animation/draw_in_window_3d_framework/renderer.py`:
  - edge segments projected and clipped per face
  - each shared edge's owner chosen per frame before drawing
  - edges drawn straight after their owning face
- Taichi-accelerated projection: edge segments are still produced for
  accelerated entries, by using the accelerated camera points.
- Renderer and viewport: a legacy mesh-edge option that routes styled edges
  through line occlusion, reported in telemetry.
- `Animation/ported_demos/profiling_host.py` (or the shared launcher argument
  parser): the `--legacy-mesh-edges` command-line switch for every profiling
  launcher.
- `Animation/ported_demos/town_hot_reload_world.py`: an option to draw the hill
  grid as styled mesh edges, and `face_attached=True` on `ROOF_EDGES`,
  `BOULDER_EDGES`, and `FLOATING_ISLAND_ROCK_EDGES`.
- `Animation/ported_demos/complex_cave_hot_reload_world.py` and
  `volcano_cave_hot_reload_world.py`: their `ROCK_EDGES` style switches to
  face-attached drawing.
- `Animation/ported_demos/open_room_hot_reload_world.py` (the wizard room): a
  floor battle grid of utility lines over an underlay floor.
- Tests in `tests/` for tagging, ownership, clipping, and avoiding the
  line-occlusion pass.
- Documentation: `README.md`, `TAICHI_DEMO_MODES.md`, `HIGH_LEVEL_DESIGN.md`, and the
  scene-class-documentation skill.
- No new dependencies.
