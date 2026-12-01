# DCG_Test_Map

Testing a zooming tabletop game map with my DearCyGui fork.

## Repo layout

- `Demos/` is a git submodule pointing at `https://github.com/khazaddim/Demos.git`
- `examples/` contains small standalone DearCyGui scripts focused on drawing containers

Initialize the submodule after cloning:

```bash
git submodule update --init --recursive
```

## Running the examples

These examples are meant to be used with your DearCyGui fork, including the branch
that contains your multi-controller work.

```bash
python /absolute/path/to/examples/01_draw_in_window_world.py
python /absolute/path/to/examples/02_draw_in_plot_zoom_levels.py
python /absolute/path/to/examples/03_draw_stream_animation.py
python /absolute/path/to/examples/04_draw_stream_arrow_keys.py
python /absolute/path/to/examples/05_drawing_scale_basics.py
python /absolute/path/to/examples/06_pan_camera_edge_band.py
python /absolute/path/to/examples/07_pan_camera_perspective_tilt.py
python /absolute/path/to/examples/08_Camera_tilt_simple.py
python /absolute/path/to/examples/09_pan_camera_perspective_fullscreen.py
python /absolute/path/to/examples/10_pan_camera_perspective_rotation.py
python /absolute/path/to/examples/11_dearcygui_cpu_3d_map.py
```

## What the examples cover

- `01_draw_in_window_world.py` explores `DrawInWindow`, `DrawingScale`, and `DrawingList`
- `02_draw_in_plot_zoom_levels.py` explores `DrawInPlot`, `DrawingClip`, and zoom-based culling
- `03_draw_stream_animation.py` explores `DrawStream` for frame-based character animation
- `04_draw_stream_arrow_keys.py` explores `DrawStream` plus `KeyDownHandler`-driven movement
- `05_drawing_scale_basics.py` explores `DrawingScale` transform fundamentals (`origin` + `scales`)
- `06_pan_camera_edge_band.py` explores camera panning with edge-band/dead-zone behavior
- `07_pan_camera_perspective_tilt.py` introduces projective tilt and source-space clipping
- `08_Camera_tilt_simple.py` isolates the basic rectangle-to-trapezoid transform
- `09_pan_camera_perspective_fullscreen.py` fills the viewport and reveals more world depth with inclination
- `10_pan_camera_perspective_rotation.py` combines centered inclination, world rotation, inverse-projected camera tracking, and flicker-free double buffering
- `11_dearcygui_cpu_3d_map.py` implements a true CPU-side 3D camera, raised box meshes, clipping, culling, shading, and painter-sorted faces using only DearCyGui drawing primitives

## Perspective map learning path

Start with `05` for affine coordinates, then read `07`, `09`, and `10` in that
order. Demo `10` contains a ground-up lesson in its module docstring and is the
canonical reference for a rotating game map with moving pieces.

The central lessons are:

1. Keep game state in world space and convert it to source and screen space only
	for drawing or screen interaction.
2. Transform order matters. Rotate the world around the camera focus before
	applying camera scaling and perspective.
3. Inclination and rotation must share one central anchor. Normalize the
	homography scale there to avoid focus drift and rotation-dependent stretching.
4. Clip geometry in source space before applying the homography.
5. Never clear and rebuild the visible projected layer. Build a hidden back
	layer, then swap complete layers under their common parent mutex. This avoids
	intermittent black frames from rendering a partially rebuilt scene.

The repository-local
[`dcg-perspective-map-patterns`](.github/skills/perspective_map_patterns/SKILL.md)
skill contains the reusable formulas, implementation patterns, anti-patterns,
and cheap numerical validation checks behind these demos.

Demo `11` is the next architectural step when map objects need real height. It
stores geometry as `(x, y, z)`, projects it through a pinhole camera, and gives
DearCyGui the resulting 2D faces. Its painter ordering is intended for separated
convex tabletop objects; intersecting meshes would require face splitting or a
renderer with a per-pixel depth buffer.

For the larger reference demo, inspect `Demos/main_demo/drawings.py`.

## Optional Taichi exact-test profiling

### Lakeside hillside town

Run the separate hillside experiment (the original town is unchanged):

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py
```

The [editable world](Animation/ported_demos/hillside_town_hot_reload_world.py)
combines gently rolling faceted terrain, three long road traverses joined by
squared-off hairpins, seven houses on adjoining downhill terraces, a larger
80-by-80 corner lake, and generated transparent broadleaf, pine, and
flowering-shrub sprites in varied-size clusters, including three dense forest
groves with nine trees and low undergrowth each. Arrow keys move the
terrain-following avatar; houses,
tree trunks, and water block movement. Pitch/yaw/zoom and **Reload world** use
the existing persistent host. Edit the world feature switches to compare
foliage, houses, water, roads, and face-attached terrain grid edges.

Road and water cells replace meadow cells rather than overlaying them.
Sprites are static yaw-facing billboards, not modeled trees or wind animation;
small level terraces prevent the sprite quads from intersecting the hillside.
Textures are rebuilt and retained by each candidate world module on reload.
The launcher accepts the same optional Taichi and `--legacy-mesh-edges`
switches described below.

See [Taichi demo modes and performance](TAICHI_DEMO_MODES.md) for all launch
commands and example comparisons.

All interactive profiling demos show a large live **FPS** readout above the
telemetry controls, even when telemetry is disabled or paused. It measures
viewport frame rate, not scene-rebuild throughput. Restart running demos to
load shared panel changes.

The shared profiling launchers accept independent opt-in Taichi CPU stages:
`--taichi-exact-tests` for overlap/depth tests, `--taichi-projection` for
supported solid-polygon projection/clipping, and `--taichi-broad-phase` for
sweep-and-prune candidate generation. Python remains the default. For example:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-exact-tests
```

For up to eight CPU threads, add `--taichi-cpu-threads 8`:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-exact-tests --taichi-cpu-threads 8
```

The thread option applies to every selected Taichi CPU stage. The profiling
panel records each stage's actual backend, accelerated/Python/fallback counts,
initialization, first use, and diagnostic. Compare warm stage and total-rebuild
times at matching views; extra threads can add overhead. The option requires
at least one CPU stage and cannot be used with Vulkan.

Projection and broad phase can be selected independently or together:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-projection
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-broad-phase --taichi-cpu-threads 8
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
```

Projection batches supported solid polygons with at most 32 vertices. Image
polygons and other primitives stay on Python; capacity, backend, and
near-boundary cases use complete Python recomputation. Broad phase accelerates
only sweep-and-prune; all-pairs remains Python. Candidate capacity is bounded,
and overflow recomputes the complete batch in Python. CPU stages share one
launch-owned runtime across rebuilds and world reloads. CPU projection/broad
phase cannot be combined with `--taichi-vulkan-float32`.

The headless comparison runner measures Python, one-thread, and eight-thread
stage combinations, including full retained rebuilds and parity checks:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\benchmark_taichi_stages.py --samples 1 --warmups 0 --case sparse-100 --mode python --mode projection-cpu-1t --mode broad-phase-cpu-1t --output profiling-output\taichi-stages-smoke.json
```

It also supports fixed default/wide Organic Frozen Temple, dense, and clipping
fixtures. Reports separate stage time, complete rebuild time, initialization,
first use, packing, reconstruction, backend coverage, and raw samples. This is
headless CPU-side evidence, not interactive FPS; use the live profiling panel
for interactive behavior.

The same option is available for Town, Cave, Complex Cave, Trippy Cave,
Volcano Cave, Frozen Temple, and Organic Frozen Temple. Python remains the
default; omit the option to return to the existing Python exact-test path.
The profiling panel and JSON/CSV exports identify the actual batch backend
(`python`, `taichi`, or `mixed`), Taichi/Python/fallback pair counts, and any
fallback diagnostic. Taichi initialization and each selected stage's first use
are reported separately. Telemetry starts enabled for this opt-in so the cold
first rebuild and later warm rebuilds are both recorded; the normal exact-stage and
total-rebuild timing boundaries are unchanged. Unsupported pairs fall back
individually to Python. If Taichi is missing or a recognized runtime failure
occurs, the incomplete batch is discarded, the full batch is evaluated in
Python, and later rebuilds remain on Python with the failure shown in diagnostics.

For an **experimental GPU comparison**, run:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-vulkan-float32
```

This uses Vulkan and single precision for exact overlap tests only; projection,
sorting, and other renderer work remain on the CPU. Single precision can
produce incorrect overlap decisions and visual ordering artifacts. The
profiling panel identifies the experimental mode in its diagnostic and reports
fallbacks. It is not a GPU frame-time measurement. Omit the option or use
`--taichi-exact-tests` for the established CPU path.

### Comparing camera-transform reuse

Camera-space vertex reuse is on by default. To compare it with the original
repeated-transform path, restart any of the seven profiling launchers with
`--no-reuse-camera-transforms`. For example:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-exact-tests --no-reuse-camera-transforms
```

Omit that option to turn reuse back on. The profiling panel and JSON/CSV
`counters.reuse_camera_transforms` identify the selected mode. For a useful
comparison, keep the world, camera, viewport, and Taichi setting the same;
compare warm `projection_clipping` and total-rebuild samples after resetting
the rolling window in each run. For an introduction to the rendering phases
and how the polygon data is reused, see
[Camera transform reuse](Animation/draw_in_window_3d_framework/CAMERA_TRANSFORM_REUSE.md).

### Comparing styled mesh edges

Grid lines and accent edges that belong to a mesh (the town hill grid, roof,
boulder, and floating-island edges, and the cave rock edges) are drawn
*face-attached*: each edge is drawn right after the face that owns it, so later,
nearer faces cover it by painter order and the edge never goes through the
expensive line-occlusion stage. To compare against the old drawing, restart any
profiling launcher with `--legacy-mesh-edges`. It draws the same edges, with the
same colours and thicknesses, as standalone world lines through line occlusion,
and combines with every Taichi option:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --legacy-mesh-edges
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --legacy-mesh-edges --taichi-projection --taichi-broad-phase
```

The profiling panel's `Mesh edges:` line and the JSON/CSV
`counters.legacy_mesh_edges`, `counters.styled_edge_segments`, and
`counters.styled_edge_lines` identify the mode. Measured medians at yaw −35°,
pitch 55°, zoom 1.0, world centre, 1100×700 (Python backends):

| World | Line occlusion, legacy → face-attached | Total rebuild, legacy → face-attached |
| --- | --- | --- |
| Town (defaults) | 156 ms → 0.2 ms | 205 ms → 47 ms |
| Complex cave, `MESH_EDGES_ENABLED = True` | 6,990 ms → 327 ms | 7,347 ms → 580 ms |
| Volcano cave, `MESH_EDGES_ENABLED = True` (one sample) | 36,048 ms → 3,617 ms | 37,342 ms → 4,731 ms |

The caves ship with `MESH_EDGES_ENABLED = False`, so their default frames do not
change: their remaining line-occlusion cost comes from free-standing `Line3D`s
(complex-cave water ripples and volcano bridge stripes). A face-attached edge can
still be half-covered by a *different* object drawn later at the same screen
position, such as a road lying on the hill, as with material outlines.

## Optional Julia render pipeline (experimental)

An opt-in backend runs projection, clipping, broad phase, exact tests, ordering,
line occlusion, and styled-edge ownership in one Julia call per rebuild, and
draws with the existing Python code. Output matched the Python renderer exactly in
every parity test and benchmark run. It needs Julia and its own `.venv-julia`
(Python 3.14); the Taichi environment (`.venv-taichi`, Python 3.11) cannot run it,
and the two backends are benchmarked in separate processes.

```powershell
py -3.14 -m venv .venv-julia
.\.venv-julia\Scripts\python.exe -m pip install dearcygui==0.1.8 numpy juliacall
.\.venv-julia\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --julia-pipeline
.\.venv-julia\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --julia-pipeline --julia-threads 8
```

`--julia-pipeline` cannot be combined with any `--taichi-*` option or with
`--no-reuse-camera-transforms`, and `--julia-threads` requires it. Julia's thread
count is fixed per process. Startup takes a few seconds, the first launch also
resolves Julia packages over the network, and the first frame includes Julia
compilation. juliapkg supports Julia 1.10.3–1.11 here; other versions (1.13.4
was also tested) print a warning at launch. If Julia is missing the launcher exits
with a message; if the backend fails mid-run, rendering falls back to Python and
the panel says why. See [JULIA_PIPELINE.md](JULIA_PIPELINE.md) for setup,
benchmark commands, and results.

## Interactive cave CPU profiling

Run the [cave profiling example](Animation/ported_demos/cave_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\cave_hot_reload_profiling.py
```

Edit [the cave world](Animation/ported_demos/cave_hot_reload_world.py), save,
and press **Reload world**. This first style/benchmark fixture is one straight,
open-ended passage, 1,800 units long and 440 units wide, with a flat floor and
an irregular, approximately 320-unit-high mesh arch. The default camera fits
inside it; near-plane and viewport clipping reveal nearby interior rock.
The shell is one-sided and inward-facing, so an outside camera sees a cutaway,
not a solid exterior. This is not a depth-buffer renderer or a closed cave volume.

Arrow keys move the gold player along the flat floor; floor-edge collision
boundaries keep its footprint inside the passage. There is no sloped terrain,
branching, or mesh collision in this initial example. Wall/ceiling roughness
starts above the floor edges, leaving the walkable floor rectangular.

`LENGTH_SEGMENTS` and `ARCH_SEGMENTS` control workload (defaults: 60 and 12,
1,440 shell triangles plus 60 floor patches and the avatar).
`ROCK_ROUGHNESS`, dimensions, and materials control the style.
`WALLS_ENABLED`, `CEILING_ENABLED`, and `MESH_EDGES_ENABLED` allow reload-based
comparisons; the flat floor and its movement boundaries remain in every mode.
The cave launcher does not change the town host's selected world.

The shared profiling controls described below are available here too, with
exports/captures under gitignored `profiling-output\cave\`. Enable telemetry and
move/rotate/zoom to record rebuilds; idle GUI frames are not benchmark samples.

### Complex cave and side lake

The [complex cave launcher](Animation/ported_demos/complex_cave_hot_reload_profiling.py)
is a separate version; the first cave remains unchanged:

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\complex_cave_hot_reload_profiling.py
```

Edit [its world](Animation/ported_demos/complex_cave_hot_reload_world.py) and
press **Reload world**. `OUTLINE_CONTROLS` defines a winding narrow entrance,
wider asymmetric chambers, and a narrowing exit beside a lake/channel on one
side. Cross-sections generate the irregular mesh walls/ceiling and matching
flat dry floor. Opaque, shaded-by-depth-color water bands tile the lake bed
beside the dry floor, without stacked coplanar surfaces.

The player cannot cross the shoreline or cave perimeter. Collision checks the
whole square player footprint (including boundary notches between its corners).
Rock pillars use conservative square collision proxies. Water is decorative,
not a swimming or flowing-water simulation; ripples are static world lines.
The outline is a connected, x-monotone chamber chain, not arbitrary branching
or a full cave-network generator.

`SECTION_STEP`, `ARCH_SEGMENTS`, and `FLOOR_BANDS` control tessellation.
`WATER_ENABLED=False` replaces the water with traversable flat floor and removes
the shoreline restriction. `PILLARS_ENABLED` removes both pillars and their
blockers. Wall/ceiling visibility, ripple lines, and mesh edges have separate
flags; hiding walls does not remove the cave's floor boundary. All geometry and
movement configuration update together on reload, with failure preservation.
Profiling exports/captures go to gitignored `profiling-output\complex-cave\`.

### Trippy Cave

Run the [Trippy Cave launcher](Animation/ported_demos/trippy_cave_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\trippy_cave_hot_reload_profiling.py
```

[Its editable world](Animation/ported_demos/trippy_cave_hot_reload_world.py)
has a separate winding outline, violet rock, cyan floor veins, ten clusters of
faceted crystals, and bright floating gems. The floor is flat and traversable;
crystal clusters have conservative square collision bounds derived from their
mesh vertices, while floating gems leave room for the player underneath.
There is no water in this variant. The neon appearance uses solid colors and
directional face shading, not bloom, dynamic lighting, or animation.

Edit `OUTLINE_CONTROLS`, crystal placements, palettes, or tessellation and press
**Reload world**. `CRYSTALS_ENABLED` removes both crystal geometry and blockers;
`FLOATING_GEMS_ENABLED` and `FLOOR_VEINS_ENABLED` independently simplify the
visual workload. Floor veins are flush replacement patches, not coplanar
overlays. Wall/ceiling visibility and mesh-edge flags also remain available.
Exports/captures go to gitignored `profiling-output\trippy-cave\`.

The natural complex cave retains its existing appearance and behavior. It and
Trippy Cave share [stateless cave geometry helpers](Animation/ported_demos/cave_geometry.py),
but each reloadable world owns its outline, materials, props, and feature flags.

### Volcano Cave

Run the [Volcano Cave launcher](Animation/ported_demos/volcano_cave_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\volcano_cave_hot_reload_profiling.py
```

[The volcano world](Animation/ported_demos/volcano_cave_hot_reload_world.py)
places a rugged basalt island inside a lava moat, with two stone bridges
to an outer rocky rim and a third bridge to a smaller secondary island.
A radially tessellated, approximately 620-unit-high
dome encloses the chamber. Its inward-facing mesh and the existing near-plane
and viewport clipping give close interior views and zoomed-out cutaways.
The main island rises from 60-unit shoreline cliffs to an approximately
160-unit central summit, with additional ridges. The secondary island rises
from a 55-unit edge to its own smaller summit. The player follows the actual
terrain triangles rather than staying at lava height.

Lava blocks movement, including partial player-footprint overlaps. Stone
bridges have cambered decks, extruded stone side walls, hollow arches
underneath, and solid end abutments, following the town arch's mesh-section
pattern. Lava remains visible below the spans. All three bridges are
traversable; collision uses the same dry
floor triangles as the scene, checking clipped coverage rather than just the
player center or corners. Basalt boulders have conservative mesh-derived
collision boxes, and their contact edges conform to terrain triangle
boundaries so ridges do not poke through their bases. The orange/yellow lava is static solid-color geometry, not
fluid animation, bloom, or a damage simulation.

`ISLAND_RADIUS`, `LAVA_OUTER_RADIUS`, `DOME_RADIUS`, `DOME_HEIGHT`, and bridge
angles control layout. `ISLAND_EDGE_HEIGHT`, `ISLAND_PEAK_HEIGHT`,
`ISLAND_RELIEF`, and the secondary-island settings control elevation;
bridge camber and arch-rise settings control the structural spans.
`SECTORS`, `ISLAND_RINGS`, `LAVA_BANDS`, and `DOME_RINGS` control workload.
With the default secondary-island fractions, use a multiple of six lava bands
to keep its bridge landing aligned with the island edge.
`LAVA_ENABLED=False` replaces lava with a continuous traversable stone slope. Disabling
`BRIDGES_ENABLED` removes the dry moat crossings; bridge lines depend on both
lava and bridges. `SECONDARY_ISLAND_ENABLED` and `SECONDARY_BRIDGE_ENABLED`
control the extra island and its connection. Dome, boulders, and mesh edges
have separate flags. Save and press **Reload world** to replace geometry,
collision, terrain support, and traversal settings together. Camera focus
height updates on reload, and Reset view samples the center's current height.
During movement the camera follows the player's elevation. Its dead-zone
offsets use the player's height plane so lava gaps do not stall camera tracking.
Exports/captures go to gitignored `profiling-output\volcano-cave\`.
The earlier cave worlds remain unchanged.

### Frozen Temple

Run the [Frozen Temple launcher](Animation/ported_demos/frozen_temple_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\frozen_temple_hot_reload_profiling.py
```

[Its editable world](Animation/ported_demos/frozen_temple_hot_reload_world.py)
is an original icebound sanctuary: a long vaulted hall, blue frozen floor tiles,
twelve frosted stone pillars, a central crystal shrine with three ice spires,
six bronze braziers, fallen masonry, and hanging icicles. The inward-facing
walls and roof support viewport/near-plane cutaways. The floor is flat and
traversable; pillars, shrine, braziers, and rubble have mesh-derived conservative
square blockers. Icicles hang above player height and do not block the floor.
The hall ends are open. Ice is opaque solid-color geometry, not translucent
refraction, and warm floor patches/flames are static colors, not dynamic lights
or animation. Movement has no slipping mechanic.

Edit placements, materials, `WALL_HEIGHT`, `ROOF_RISE`, or tessellation
(`SECTION_STEP`, `ARCH_SEGMENTS`, `FLOOR_BANDS`) and press **Reload world**.
Pillar, shrine, brazier, and rubble switches remove both geometry and blockers.
Icicles depend on the ceiling switch; wall/ceiling visibility does not remove
the floor perimeter. Floor cracks and optional mesh edges have separate flags.
Warm tiles replace ordinary floor tiles without coplanar overlays and disappear
when braziers are disabled. Invalid placements/headroom preserve the active
world on reload. Profiling exports/captures go to gitignored
`profiling-output\frozen-temple\`. Existing cave worlds and hosts are unchanged.

### Organic Frozen Temple

Run the [Organic Frozen Temple launcher](Animation/ported_demos/organic_frozen_temple_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py
```

[Its separate editable world](Animation/ported_demos/organic_frozen_temple_hot_reload_world.py)
uses the complex cave's asymmetric chambers, narrow winding approaches, and
irregular mesh shell, with the frozen temple's blue stone, frosted pillars,
crystal shrine, bronze braziers, hanging icicles, and fallen masonry.
The former side lake is opaque, solid, traversable ice; disabling
`FROZEN_LAKE_ENABLED` replaces it with ordinary frozen floor. There is no water
hazard, slipping mechanic, dynamic lighting, or transparency.

An ornate rectangular doorway is cut into a cave end wall at the narrow
entrance, with frosted stone jambs, a lintel, and gold/bronze geometric trim.
The approach outside the doorway is uncovered. The opening is a real hole in
the wall, not a dark painted panel: the player can walk through it, while the
wall and jambs block the full player footprint. `DOOR_X`, `DOOR_WIDTH`, and
`DOOR_HEIGHT` control it. The door position inserts an exact shell station
when needed; the frame must fit beneath the cave arch. There are no door leaves
or opening animation. `DOORWAY_ENABLED=False` removes the entrance wall,
ornament, and their blockers.

The main chamber also has a larger ornate doorway opposite the frozen lake.
It opens into a recessed sanctum with a frosted lintel, bronze/gold trim,
and a bright warm interior with a graded pool of light-colored floor squares.
The lower back wall is one unshaded `Polygon3D` quad, without the old vertical
glow strips. Flat chamber tiles also render as single polygons, rather than
independent mesh triangles, removing their internal diagonal seams.
`GLOW_MATERIAL` controls the bright wall, and `GLOW_FLOOR_MATERIALS` controls
the warm floor palette. These are opaque authored colors, not a translucent
box, dynamic lighting, scattering, or bloom.
The wall mesh is actually cut away, the player can enter the recess,
and its jambs, sides, and back wall block movement. `SANCTUM_X`,
`SANCTUM_WIDTH`, `SANCTUM_HEIGHT`, `SANCTUM_FRONT_Y`, and `SANCTUM_BACK_Y`
control placement; the recess must remain inside the original floor perimeter.
`SANCTUM_ENABLED` restores the original chamber wall/floor when disabled;
`SANCTUM_GLOW_ENABLED` removes only the warm appearance.
The framework supports real RGBA surface blending (alpha 0 to 255), verified
with DearCyGui framebuffer capture, but transparency does not emit light onto
other objects. Translucent box faces are double-sided and retain depth order
when non-line-occluding; opaque decorative underlays retain their existing
behavior. A running host must be restarted to load framework changes, whereas
this world's color/geometry edits still use **Reload world**.

`ICE_RIDGE_ENABLED` sculpts a projecting ice ledge into the upper chamber walls
over `RIDGE_X_RANGE`, rather than stacking intersecting decorative geometry.
More icicles hang from its underside with player clearance. `RIDGE_WIDTH`
controls the projection (between 12 and 40 units). The ridge depends on walls,
and its icicles also depend on the ceiling/ice switches. The sanctum cuts away
the original wall and ledge in its footprint so neither crosses the doorway.

Edit the world and press **Reload world**. Feature switches replace geometry
and collision together; icicles depend on the ceiling. Floor perimeter checks
remain active when walls are hidden. Mesh props use conservative square
blockers and must fit below the actual generated roof. Profiling output goes
to gitignored `profiling-output\organic-frozen-temple\`.
The linear frozen temple and natural complex cave retain their existing
appearance and movement. Both frozen temples reuse the stateless faceted-prop
builder in [the cave geometry helpers](Animation/ported_demos/cave_geometry.py);
each world still owns its materials, placements, and reload flags.

### Wizard Room

Run the [Wizard Room launcher](Animation/ported_demos/wizard_room_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\wizard_room_hot_reload_profiling.py
```

It loads [the open-room world](Animation/ported_demos/open_room_hot_reload_world.py),
a four-wall, open-ceiling wizard's room with furniture and a textured rug,
through the shared profiling host. The town host's `WORLD_MODULE_NAME` switch
is no longer needed to profile it. Profiling output goes to gitignored
`profiling-output\wizard-room\`.

The floor has a tabletop battle grid, controlled by `FLOOR_GRID_ENABLED`
(default `True`), `FLOOR_GRID_STEP` (default `GRID_STEP`, 4.0), and
`FLOOR_GRID_COLOR` in the world file; edit and press **Reload world** to
compare. The grid is a set of `UTILITY` lines over a non-occluding floor, so
walls, furniture, and the rug cover it by draw order without line occlusion or
extra polygons. At the measured view above, the total rebuild was about 134 ms
with the grid off and 127–141 ms with it on, within noise. A first version that
built the floor from grid-cell quads cost 428 ms at step 4 (224 ms at step 8)
because of the extra floor triangles to sort, and was dropped.

### Throne Room

Run the [Throne Room launcher](Animation/ported_demos/throne_room_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py
```

The separate [reloadable world](Animation/ported_demos/throne_room_hot_reload_world.py)
has a 180-by-270 gridded stone encounter floor, dark central aisle, crown inlay, tall
pillars and walls, a raised throne, and ornate night-sky window panels beside
the throne and along the adjacent left wall. Only one throne-side window has
a crescent moon; the other windows show moonless night skies. Windows follow
their wall's visibility switch. The windows are decorative textured panels, not see-through
openings. Textured faces retain their artwork when partially outside the
viewport or crossing the camera near plane. The front
and right walls are hidden by default for visibility;
wall, window, pillar, throne, elevation, divider, and grid switches can be
edited and applied with **Reload world**. Pillars and the raised dais block
movement. `ELEVATED_AREAS_ENABLED` adds walkable side galleries, six-tread
stairways, and a raised throne terrace. Movement follows the actual tread and
landing heights; low parapets block gallery edges. The architecture is 50%
larger in all three dimensions than the original room, while the player and
4-unit battle grid are unchanged. Side galleries are widened further to
18 units, with pillars shifted inward so players can move sideways by at
least two grid squares after accounting for their footprint and collision gap.
The throne stair entrances
are set back from the divider to leave room for the player and collision
clearance to turn in from the central aisle. `DIVIDER_ENABLED` adds a
low cross-room wall with a central aisle opening. The throne dais itself
remains a scenic blocker above the terrace. Disabling elevation restores the
original flat floor and scenic dais step. Profiling
starts with the player and camera rotation target at the room center; camera
following can move the target during play. Profiling output goes to gitignored
`profiling-output\throne-room\`.

## Interactive town CPU profiling

Run the [profiling town](Animation/ported_demos/town_hot_reload_profiling.py):

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py
```

It reuses the [original host](Animation/ported_demos/town_hot_reload.py) and
[world module](Animation/ported_demos/town_hot_reload_world.py); the original
host still starts without instrumentation. Both retain yaw/pitch/zoom sliders,
arrow-key movement, terrain following, reset, and the startup
`USE_SWEEP_AND_PRUNE` switch. Move/resize the profiling window as needed.
The shared camera zoom range is 0.25x to 16x (default 3.5x), including the cave
launcher.

### Experimental coplanar edge filter

The shared host has an opt-in `USE_COPLANAR_EDGE_FILTER` startup switch, default
`False`. Set it to `True` in [the host](Animation/ported_demos/town_hot_reload.py)
before launching a profiling world to try automatic filtering of horizontal
coplanar polygons that share a projected edge and pass the existing separation
test. Both polygons remain visible; overlapping or uncertain pairs use the
normal exact test. The profiling panel reports candidates, exact tests, and
skipped pairs separately. Fewer exact tests do not necessarily mean a faster
rebuild.

The headless [comparison runner](Animation/ported_demos/benchmark_coplanar_filter.py)
checks baseline and experimental ordering at four organic temple views and a
500-face synthetic workload. It times collection, projection, and instrumented
sorting, not node creation, publication, or interactive FPS. For example:

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\benchmark_coplanar_filter.py --samples 5 --warmups 1 --output profiling-output\coplanar-comparison.json
```

The runner refuses to overwrite an existing report. It runs the baseline then
the experiment sequentially for each view, so external load or drift can distort
comparisons. Five samples give a nearest-rank P95 equal to the maximum; repeat
on an otherwise idle machine before drawing performance conclusions.

### Headless Taichi exact-test experiment

The [Taichi comparison runner](Animation/ported_demos/benchmark_taichi_exact.py)
uses an optional `.venv-taichi` environment with Taichi, NumPy, and DearCyGui.
It does not launch a viewport or change the demo's sorter. It feeds identical
projected entries and candidate pairs (coplanar filter off) to Python and
Taichi CPU with one and multiple threads, using `float64`. From the repository
root, with other tests and benchmarks idle:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\benchmark_taichi_exact.py --samples 20 --warmups 2 --threads 8 --output profiling-output\taichi-exact-temple.json
```

For a smoke test, add `--case synthetic-100`, use one sample and zero warmups,
and choose a fresh output filename. The full run checks four Organic Frozen
Temple views and three synthetic workloads. The JSON reports actual backend
pair counts, initialization and first-call latency separately from warm
end-to-end exact-test timings. It excludes projection, broad phase, parity
checks, graph ordering, and drawing; it does not measure FPS. Unsupported
polygon sizes and scratch overflow fall back per pair. A backend failure,
full fallback, or parity mismatch fails the run rather than publishing a
successful comparison.

To compare a GPU backend too, add `--gpu vulkan`, `--gpu cuda`, or
`--gpu dx11` and use a fresh output filename. GPU mode defaults to `float64`
and fails if the requested backend cannot run it. `--gpu-float32` is a
separate precision experiment: it relaxes only the tolerance on numeric
depths, not checks for depth presence, directed edges, ordering, or cycles.
For example, to probe Vulkan on a `float32`-only device:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\benchmark_taichi_exact.py --gpu vulkan --gpu-float32 --case temple-yaw0-zoom3.5 --samples 20 --warmups 2 --output profiling-output\taichi-vulkan-default.json
```

GPU exact-stage timings include dispatch, transfers, and synchronization.
A GPU mismatch stops the comparison and does not write a success report.

### Comparing world features

Edit world constants, save, and press **Reload world**. Existing feature flags
are retained. New independently editable switches default to `True`:

| Switch | What it removes when false |
| --- | --- |
| `HOUSES_ENABLED` | House walls/roofs and their collision blockers |
| `ROAD_ENABLED` | Road geometry; independent of `ROAD_TEXTURE_ENABLED` |
| `FLAT_GRID_ENABLED` | Flat utility grid lines |
| `HILL_GRID_ENABLED` | Hill grid lines, not the hill mesh or support surface |
| `BORDER_ENABLED` | Decorative border, not world movement bounds |
| `MESH_EDGES_ENABLED` | Explicit mesh-edge overlays, not meshes or material face outlines |
| `WINDMILL_ENABLED` | Animated tower billboard and its textures, not the tower |

For an alternative hill grid, set `HILL_TRIANGLE_OUTLINES_ENABLED = True` and
reload. It replaces the hill's separate grid lines with thin grey outlines on
every hill triangle, including diagonals. It defaults to `False`; when enabled
it overrides `HILL_GRID_ENABLED`. The current renderer draws these outlines as
separate lines attached to each face, without the world-line occlusion pass;
this emulates the appearance but not the node count of integrated outlines.

`HILL_GRID_STYLE_EDGES_ENABLED` (default `True`) draws the hill grid as
face-attached edges of the hill mesh: grid-cell sides get the major or minor
grid style, and the cell diagonals are not drawn. This removes the hill grid
from line occlusion and also fixes major lines that used to be drawn dashed.
Set it to `False` and reload for the previous separate `Line3D` grid.
`HILL_TRIANGLE_OUTLINES_ENABLED` still takes priority over both.

`HILL_ENABLED` controls geometry and support; `TERRAIN_FOLLOWING_ENABLED`
controls traversal policy. Effective flags show dependent features as off when
their parent is absent (for example, no tower means no windmill). The ground and
controllable avatar remain present. Road geometry is decorative and retains its
original non-blocking, non-support collision behavior.

Reload reads fresh source into an isolated candidate module, then builds
resources, scene, collisions, terrain, traversal settings, avatar support, and
configuration before replacing active references. The active module retains its
textures. A failed candidate leaves the previous module, world, resources,
configuration, and measurement history intact, with a visible error and traceback.
The panel displays the last successful configuration and scene generation.

### Panel and timing semantics

- **Enable / disable telemetry** starts/stops recording; disabled is the default.
  **Pause / resume** suspends sampling without changing scene interaction.
  Both preserve existing samples. **Reset** clears samples and failure diagnostics,
  not the scene or a running detailed capture.
- The rolling window contains the last **120 successful published rebuilds**,
  not GUI frames. Idle frames add nothing; instrumented failures increment a
  separate counter and preserve the last published frame.
- Bars rank exclusive stage means; values are latest/mean/P95 **milliseconds**.
  P95 uses nearest rank, `sorted[ceil(0.95 * N) - 1]`. Skipped stages are zero.
  Total spans back-layer preparation through publication/obsolete-node cleanup.
  `unaccounted = total - sum(exclusive stages)` includes orchestration overhead.
  Sorting stages are not counted again as an inclusive parent duration.
- Collection, projection/clipping, broad phase, exact tests, ordering, line
  occlusion, node creation, and both cleanup regions are measured on the real
  rendering path, including streams and persistent overlay synchronization.
  For average/custom sorters, the complete sort is charged to ordering and the
  overlap-specific regions remain zero. Counters retain `RenderStats` semantics:
  projected count excludes utility/background/persistent-overlay entries routed
  around sorting; emitted count includes the background and regular draw nodes,
  but not persistent-overlay nodes managed separately.
- Successful reloads reset the window. Changes in viewport size, strategy, or
  baseline/capture mode start a new window at the next successful sampled rebuild.
  Ordinary camera rotations and movement stay in one window; camera, viewport,
  strategy, effective flags, configuration hash, and generation accompany each sample.
- The panel refreshes at most **5 Hz**, outside rebuild timing. Its previous update
  cost is displayed separately. Controls only change state or enqueue actions;
  panel updates never invalidate the scene or force an extra render.

### Detailed captures and exports

**Start capture** / **Stop and save** records `cProfile` only while executing
actual rebuilds on the render thread. It excludes idle waits, panel refreshes,
world/resource construction, and file writing. It works independently of telemetry
enable/pause; telemetry sampled during capture is marked `cprofile`, never mixed
with baseline samples. Closing the host attempts to save any pending capture.
An empty capture reports that no rebuilds occurred instead of creating an invalid
profile. Save failures remain visible and retain capture data for retry; shutdown
errors also print a traceback.

Files are written with unique names under gitignored `profiling-output\town\`:

- **Export JSON:** schema version 1, integer nanosecond durations, bounded raw
  samples, workload counters, failure diagnostics, and configuration context.
- **Export CSV:** one successful sample per row, schema version and units in
  each row, stage-duration columns, and JSON-encoded camera/viewport/flags/counters
  cells. An empty window produces a header-only CSV.
- **Detailed `.prof`:** readable by `pstats` and SnakeViz, whose timing units
  are seconds. The adjacent `.prof.json` includes schema, render-thread ID,
  total attempt count, and the last 120 attempt contexts (including failures,
  workload counters on success, and an explicit omitted-context count).
  The profile aggregates the entire capture even when context history is bounded.

With SnakeViz installed in the chosen environment:

```powershell
.\.venv\Scripts\python.exe -m snakeviz profiling-output\town\<capture-name>.prof
```

For reproducible comparisons, fix viewport dimensions and sorter; use reset
and the same camera path (for example yaw 0/30/60/90, pitch 35/52/65, zoom 3.5).
Change one feature, reload, warm up once, reset telemetry, and replay the same
path. Keep initial/reload resource setup and detailed captures out of baseline
latency comparisons. Compare counters as well as durations. These are CPU-side
elapsed timings including synchronous native calls, **not GPU timings or
time-to-display**. Automated correctness tests do not establish an instrumentation
overhead budget or representative performance evidence; those remain separate
Milestone 5.5 validation/evidence tasks.

## CPU 3D pipeline profiling fixtures

The opt-in [pipeline benchmark](Animation/ported_demos/benchmark_pipeline.py)
measures the pure-Python framework's stages separately, including real DearCyGui
node creation and atomic publication. It constructs drawing lists on the calling
thread without opening a viewport or running a display/event loop.

From the repository root on Windows:

```powershell
.\.venv\Scripts\python.exe Animation\ported_demos\benchmark_pipeline.py --counts 100 500 2000 10000 --samples 5 --warmups 1 --output profiling-output\pipeline.json
.\.venv\Scripts\python.exe Animation\ported_demos\benchmark_pipeline.py --counts 100 500 --strategy all_pairs --output profiling-output\all-pairs.json
```

The runner prints per-stage median/P95 milliseconds and optionally writes JSON
with raw integer nanoseconds, counters, camera, viewport, interpreter, platform,
GC policy, sample/warmup counts, and fixture/schema versions. P95 is nearest-rank:
sort the samples and select `ceil(0.95 * N) - 1`. Five samples are a smoke run,
not a statistically strong baseline; use more samples and fresh processes for
performance conclusions. Errors abort the run with an explicit exception; failed
rebuilds are never serialized as successful measurements.

### Repeatable workloads

`build_fixture()` creates exactly **100, 500, 2000, or 10000 polygon faces**,
one retained `Polygon3D` per face. These are not box counts or mesh-vertex counts.
Four 24-by-24 screen-pixel quads per cell overlap locally, offset by six pixels
at camera depths 80/100/120/140. Cells have 64-pixel spacing in a fixed
4096-by-4096 viewport with zero yaw/pitch. The existing screen-plane fixture
helper is reused to construct perspective-consistent world geometry.

Every face survives projection. Each four-face cell produces six exact ordering
edges, so sweep-and-prune must produce `1.5 * face_count` candidates and edges.
Eight retained world lines at depth 160 cross the first eight cells; each is
partly hidden by solid faces and leaves two visible fragments. `--no-lines`
removes these lines without changing the faces. This isolates linework cost
without presenting an empty line-occlusion workload as representative.

The all-pairs option preserves the production comparison path, but the runner
rejects it at 10000 faces (49,995,000 materialized pairs). Sweep is selected
for fixtures and is also the default for `OverlapDepthSorter()` and the default
`CpuRenderer3D`. The town and collision diagnostic hosts enable their startup
`USE_SWEEP_AND_PRUNE` switches by default. To opt out, construct
`OverlapDepthSorter(use_sweep_and_prune=False)` or set the host's switch to
`False`. Explicit all-pairs regression tests and comparison benchmarks remain.
The [existing sorting benchmark](Animation/ported_demos/benchmark_overlap_sort.py)
remains the source for dense, separated, and other worst-case sort workloads.
The new [stage tests](tests/test_draw_in_window_3d_milestone5_5.py) also exercise
near-plane and viewport clipping, complete rejection, and cyclic graph fallback.
The all-visible scaling fixture alone is not a clipping-heavy or dense-scene
performance claim.

### Callable stages and timing accounting

| Region | Callable boundary |
| --- | --- |
| Retained traversal and packet construction | `CpuRenderer3D.collect_packets` |
| Projection, clipping, material resolution | `CpuRenderer3D.project_packets` |
| Bounds and selected candidate generation | `OverlapDepthSorter.generate_candidates` |
| Polygon intersection, ray-plane depths, directed constraints | `OverlapDepthSorter.test_overlaps` |
| Graph allocation, edge deduplication, heap sort, cycle fallback | `OverlapDepthSorter.order_entries` |
| Line/face tests and visible-fragment preparation | `CpuRenderer3D.prepare_line_occlusion` |
| DCG nodes, background, and optional persistent overlays | `CpuRenderer3D.emit_entries` |
| Hidden-layer preparation | `FramePublisher.prepare_back_layer` |
| Mutex-protected swap and obsolete-node deletion | `FramePublisher.publish_back_layer` |

These are the same boundaries used by the normal renderer/publisher, and can be
called independently with prepared inputs. Collection and projection return
materialized values: timing generator creation alone would omit the real work.
Emission consumes precomputed line fragments and does not repeat occlusion.
Existing rendering order, utility-line bypass, streams, and render statistics
are preserved.

`measure_fixture()` runs those boundaries sequentially for the synthetic solid
polygon/world-line workload. `total_rebuild` starts before hidden-layer
preparation and ends after publication and obsolete-node cleanup. Scene/resource
construction, context allocation, initial frame seeding, warmups, reporting, and
file writing are outside measured samples. One initial frame is always seeded,
even with zero warmups, so publication measures deletion of a populated old
frame rather than an empty startup layer.

All stage durations are exclusive. `unaccounted = total_rebuild - sum(stages)`
retains orchestration, timing-dispatch, and other gaps instead of attributing
them to numeric kernels. Uncalled regions are zero; invoked regions include
their real work even for empty inputs. The three DCG regions may be summed for
comparison, but that aggregate must not be added again to the stage total.
Likewise, inclusive `SortStats.sort_duration_seconds` is **not** another
exclusive stage. The measurement helper rejects nested regions.

These are CPU elapsed times, including synchronous native DCG calls, not GPU
execution or time-to-display. The staged fixture retains intermediate outputs
for validation; it is not an uninstrumented town-host latency baseline. Actual
rebuild telemetry, interactive panels, detailed captures, overhead budgets, and
town comparison evidence remain later Milestone 5.5 tasks.
