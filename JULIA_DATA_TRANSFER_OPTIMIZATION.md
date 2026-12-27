# Julia pipeline: data-transfer optimization opportunities

This note describes follow-up experiments to reduce warm, end-to-end rebuild time
without changing what the town renderer draws. An opt-in static input cache is
now available; the other approaches below remain proposals. Prioritize
measurements and parity over avoiding copies at any cost.

## Current path and evidence

1. By default, the renderer collects `WorldRenderPacket` objects from the scene on every rebuild
   ([`renderer.py`](Animation/draw_in_window_3d_framework/renderer.py#L245),
   [`scene.py`](Animation/draw_in_window_3d_framework/scene.py#L187)).
2. `FramePacker.pack` creates Python lists and then NumPy arrays for packet
   metadata, vertices, edges, and preprojected points. Images, billboards, and
   other unsupported kinds may also be projected in Python during this step
   ([`julia_pipeline_backend.py`](Animation/ported_demos/julia_pipeline_backend.py#L177)).
3. One Julia call accepts those arrays and writes results into a reusable workspace
   ([`run`](Animation/ported_demos/julia_pipeline_backend.py#L404),
   [`render_frame!`](julia/DcgRenderPipeline/src/pipeline.jl#L4)).
4. `_unpack` converts workspace vectors to lists and constructs ordered
   `ProjectedRenderEntry` and `PreparedDrawEntry` objects. `emit_entries` then
   creates DearCyGui drawing nodes
   ([`_unpack`](Animation/ported_demos/julia_pipeline_backend.py#L435),
   [`emit_entries`](Animation/draw_in_window_3d_framework/renderer.py#L568)).

**The NumPy-to-Julia boundary is already shared-memory**, not a full copy of
the numeric inputs. JuliaCall wraps Python arrays as `PyArray`; for supported
strided Julia arrays, `np.asarray` can similarly expose a view. In a local
`.venv-julia` probe, a Julia write to a NumPy `float64` array changed the
original, and a NumPy write to a view of a Julia `Float64` vector changed the
Julia vector. This establishes sharing for those examples, not for every
possible dtype or layout. See the upstream
[Python-to-Julia conversion rules](https://juliapy.github.io/PythonCall.jl/stable/conversion-to-julia/)
and [JuliaCall array reference](https://juliapy.github.io/PythonCall.jl/stable/juliacall-reference/#juliacall.ArrayValue).

For context, the earlier one-thread Julia **headless town** benchmark reported
median collection / pack / Julia pipeline / unpack / total rebuild times of
1.18 / 0.70 / 0.29 / 2.01 / 5.52 ms, respectively. It used 10 measured
samples after 3 warmups; those are historical results, not measurements of the
current town with its added islands. The parts are separate medians, so do not
expect them to add up to the total. The reported Julia pipeline time is the
backend's internal numeric-stage timing, not a separate measurement of every
Python-to-Julia call overhead. Details and other workloads are in
[JULIA_PIPELINE.md](JULIA_PIPELINE.md#where-the-time-goes).

## 1. Cache static geometry and packed input

An experimental implementation is available with `--julia-static-cache`; see
[the launch and benchmark commands](JULIA_PIPELINE.md#commands). The sketch
below explains the broader design considerations, not its literal API. The
implementation uses scene and supported-object change notifications to avoid
rechecking all static objects; values that cannot be tracked safely remain
dynamic.

**Hypothesis:** Most town geometry does not change when the camera rotates.
Avoiding repeated packet construction and packing for that subset may save
both collection and packing time.

**Affected code:**

- [`Scene3D` and `WorldRenderPacket`](Animation/draw_in_window_3d_framework/scene.py#L187):
  scene membership, visibility, and packet structure.
- [`CpuRenderer3D.collect_packets`](Animation/draw_in_window_3d_framework/renderer.py#L391)
  and [`FramePacker.pack`](Animation/ported_demos/julia_pipeline_backend.py#L177):
  collection and packet-to-array conversion.
- [`HotReloadTownController`](Animation/ported_demos/town_hot_reload.py#L159):
  successful world replacement and movement; the avatar is mutated in place.
- [`town_hot_reload_world.py`](Animation/ported_demos/town_hot_reload_world.py):
  world geometry, optional windmill billboard, and feature switches.

An illustrative cache policy, **not an existing API**:

```python
# Pseudocode: requires an explicit static/dynamic classification and revision API.
if scene_identity != cache.scene_identity or static_revision != cache.static_revision:
    cache.static_packets, cache.static_buffers = rebuild_static_part(scene)

dynamic_packets = collect_dynamic_part(scene, frame)  # includes the moving avatar
pack_dynamic_part(dynamic_packets, frame)
assemble_in_original_scene_order(cache.static_buffers, dynamic_packets)
```

Design considerations:

- Scene generation is a useful *reload* invalidation signal, but it is not a
  complete mutation version: objects can move or change visibility/materials
  without a reload, and the renderer currently does not receive that generation.
  The experimental cache therefore uses scene and object change tracking, with
  dynamic fallback for untrackable values. Do not rely on `id(scene)` alone.
- Preserve original packet order and stable indices, edge-key ownership and
  offsets, material flags, and `legacy_mesh_edges` behavior. Camera-dependent
  billboards, image/preprojected entries, streams, and other frame-dependent
  collection must remain dynamic unless their dependencies are tracked.
- Recompute camera-dependent projection, clipping, sorting, and occlusion for
  each changed view. Avoid retaining the old world's objects or textures after
  a successful reload. A failed reload must continue using the old scene.
- Measure whether combining static and dynamic blocks reintroduces enough
  copying to outweigh the saving. A cache also consumes memory and adds
  invalidation complexity.

## 2. Reduce output copying and reconstruction

**Hypothesis:** Fewer temporary lists or fewer Python entry objects could
reduce `_unpack`, which was larger than pack in the historical town run.

**Affected code:**

- [`_to_numpy` and `_unpack`](Animation/ported_demos/julia_pipeline_backend.py#L292)
  convert workspace buffers, call `.tolist()`, and create entries.
- [`Workspace`](julia/DcgRenderPipeline/src/workspace.jl#L39) holds reusable
  Julia vectors; [`fit!`](julia/DcgRenderPipeline/src/workspace.jl#L123)
  can resize them on the next call.
- [`PipelineOutput` and `emit_entries`](Animation/draw_in_window_3d_framework/renderer.py#L55)
  define the current materialization and drawing contract.

One small experiment is to avoid converting `status` to a list and then back
to an array solely for a NumPy calculation:

```python
# Sketch for the existing _unpack calculation; benchmark against .tolist().
status = np.asarray(ws.status)  # view for this supported Julia vector
julia_projected = np.isin(packed.pkt_i[:, 0], (KIND_POLYGON, KIND_LINE))
julia_ok = int(np.count_nonzero(status[julia_projected] == STATUS_OK))
```

For larger gains, investigate a buffer-backed or lazy prepared-entry interface
that materializes only the Python values required by the emitter. This would
need changes to both the backend and emitter, not just replacing `.tolist()`.
Preserve draw order, material resolution/shading, edge ownership, line fragments,
background and persistent overlays, and Python-projected fallback entries.

**Lifetime matters:** views into workspace vectors are valid only while their
underlying storage remains valid and unchanged. Consume them before the next
Julia call, resize, or mutation; do not retain them in a published frame or
across threads without an explicit ownership scheme. Current `.tolist()` calls
create independent snapshots. Also, per-element NumPy scalar conversion can be
slower than one bulk `.tolist()` followed by Python indexing; compare both.

## 3. Reuse buffers or pack in compiled code

**Hypothesis:** Reusing correctly sized numeric buffers, or moving packet
flattening into a compiled routine, may reduce temporary allocations. It will
not remove the need to traverse Python object data unless its representation
also changes.

**Affected code:**

- [`FramePacker.pack`](Animation/ported_demos/julia_pipeline_backend.py#L177):
  list construction and `np.array(...).reshape(...)` at the end.
- [`PackedFrame`](Animation/ported_demos/julia_pipeline_backend.py#L146):
  array ownership and Python-side metadata for fallback entries and edges.
- [`render_frame!`](julia/DcgRenderPipeline/src/pipeline.jl#L4):
  expected shapes, element types, and zero-based offsets.

For example, a reusable buffer can provide a view of its active rows:

```python
# Illustrative only: actual packing must write every field and all companion arrays.
if capacity < packet_count:
    capacity = max(packet_count, max(1, capacity * 2))
    pkt_i = np.empty((capacity, PKT_I_COLUMNS), dtype=np.int32)
active_pkt_i = pkt_i[:packet_count]
# Fill active_pkt_i completely before passing it to Julia.
```

Test direct filling against today's list-then-bulk-conversion strategy: writing
individual NumPy elements from Python can be slower even with fewer
allocations. An optional compiled packer is a larger dependency/build decision;
first establish that packing remains worth optimizing after caching. Both
approaches must preserve `int32`/`float64` types, dimensions, zero-based
offsets, empty-array handling, and output parity. Keep arrays alive until the
Julia call completes; do not concurrently overwrite or resize them.

## Validation and measurement plan

1. Change one strategy at a time behind an opt-in path while comparing it with
   the unchanged backend. Add parity cases for camera motion, resize, avatar
   movement, object/feature changes, successful and failed reload, clipping,
   styled edges, lines, billboards, and overlays. Verify no Julia fallback.
   The existing [`compare_outputs`](Animation/ported_demos/julia_pipeline_parity.py#L39)
   and [`test_julia_render_pipeline.py`](tests/test_julia_render_pipeline.py)
   check ordering, geometry, counters, and emitted nodes; extend them for each
   new cache/lifetime contract. Also test that later frames cannot mutate
   previously published results.
2. Run focused parity tests with the Julia environment, for example:

   ```powershell
   .\.venv-julia\Scripts\python.exe -m pytest tests\test_julia_render_pipeline.py -q
   ```

   A skipped Julia fixture is not a passed Julia parity check.
3. Establish a smoke baseline and then matching longer before/after runs using
   [`benchmark_julia_pipeline.py`](Animation/ported_demos/benchmark_julia_pipeline.py).
   Its `town` workload uses a fixed 900 x 600 viewport and camera yaw 37,
   pitch 35, zoom 1; it is not an interactive camera-movement benchmark.
   The runner performs a reference parity check before timing. Use new paths:

   ```powershell
   .\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --case town --mode julia --samples 1 --warmups 0 --julia-threads 1 --output profiling-output\julia-town-smoke.json
   .\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --case town --mode julia --samples 10 --warmups 3 --julia-threads 1 --output profiling-output\julia-town-before.json
   ```

   Run sequentially, without competing benchmarks or interactive rendering.
   After an optimization, repeat the longer command with a distinct `after`
   output path and the same scene content/configuration, interpreter, camera,
   thread count, and machine conditions; record both code revisions and any
   uncommitted changes. The runner refuses to overwrite an existing report.
   It prints a mode heading before completing workloads and writes the report
   at the end.
4. Compare pack, Julia numeric, unpack, scene collection, node creation, and
   total rebuild medians and raw samples, along with packet and sorting
   counters. Add or use a separate representative camera/movement sequence
   for cache-hit and invalidation behavior; a fixed view alone is insufficient.
   A one-sample smoke check proves execution and checked parity, not a speedup.
   Check the interactive profiling panel separately for actual user experience.

Suggested order: establish a current baseline, try static caching and the
small output-copy experiment independently, then consider an emitter redesign
or compiled packing only if measurements justify the additional complexity.
