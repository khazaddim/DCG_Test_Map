# Taichi demo modes and performance

This guide compares the interactive Organic Frozen Temple profiling modes.
Commands assume Windows PowerShell, the repository root, and the existing
`.venv-taichi` environment with Taichi, NumPy, and DearCyGui installed.

The renderer can opt into Taichi CPU acceleration independently for supported
solid-polygon projection/clipping, sweep-and-prune candidate generation, and
exact polygon-overlap/depth tests. All selected CPU stages share one
double-precision runtime. Each remains opt-in; Python is the default.
Experimental Vulkan remains limited to float32 exact tests.

Every interactive profiling demo has a large cyan **FPS** readout at the top
of its profiling panel. It measures completed viewport frames over the latest
panel-refresh interval (about 0.2 seconds), including event handling, drawing,
VSync, and idle waiting. It remains active when rebuild telemetry is disabled
or paused; `--` means no frame-rate sample is available yet. This is not GPU
throughput or the reciprocal of `total_rebuild`: the retained world can remain
unchanged across many UI frames. Restart an already-running demo to load the
updated shared panel; **Reload world** only reloads world definitions.

## Run the interactive temple

Run one command at a time. Close the window before launching another mode.

### Python baseline (no Taichi)

The default evaluates exact tests in Python. Use this as a reference:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py
```

Telemetry starts disabled for this mode: click **Enable / disable telemetry**
and move the camera to collect samples.

### Taichi CPU, one thread

Compiles and batches exact tests on the CPU; this mode does not parallelize
them across CPU cores. It is the default when Taichi is enabled:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-exact-tests
```

### Taichi CPU, up to eight threads

Runs independent exact tests in parallel on the CPU:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-exact-tests --taichi-cpu-threads 8
```

The value is a maximum Taichi CPU thread count, not a promise that all eight
threads are busy. Other positive counts are accepted. It applies to any
selected CPU stage and cannot be combined with Vulkan.

### Projection and broad phase

Select either stage independently, or combine them with each other and exact
tests. For example:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-projection
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-broad-phase --taichi-cpu-threads 8
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
```

Projection batches solid polygons of at most 32 vertices. Image polygons,
lines, text, billboards, and streams retain their Python handling. Unsupported
geometry, ambiguous near-boundary comparisons, capacity limits, or recognized
runtime failures fall back to complete Python evaluation; the panel and JSON/
CSV export identify backend coverage and diagnostics. Broad phase accelerates
only sweep-and-prune, preserves inclusive bounds and deterministic pair order,
and falls back to Python on bounded-output overflow. All-pairs is unchanged.
CPU projection or broad phase cannot be combined with
`--taichi-vulkan-float32`.

The headless stage runner compares Python, one-thread, and eight-thread modes,
both independently and with the exact stage, on sparse, dense, clipping, and
default/wide Organic Frozen Temple workloads:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\benchmark_taichi_stages.py --samples 1 --warmups 0 --case sparse-100 --mode python --mode projection-cpu-1t --mode broad-phase-cpu-1t --output profiling-output\taichi-stages-smoke.json
```

Reports include parity, raw samples, packing/kernel/reconstruction timings,
backend counts, initialization/first use, and full retained rebuild costs.
Headless results do not establish interactive FPS. Run modes sequentially and
keep the same workload and camera when comparing them.

### Stage comparison smoke results

The complete five-workload comparison was run sequentially on November 29,
2026, with one measured sample and zero warmups. The exact command was:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\benchmark_taichi_stages.py --samples 1 --warmups 0 --output profiling-output\taichi-stages-comparison-20261129-v3.json
```

Environment: Python 3.11.9, Taichi 1.7.4, Windows 10, eight logical CPUs;
`HEAD` was `2cc35041a09b9c9eff675d3750f6cc8f7cd2cc31` and the worktree contained
the current implementation changes. Each mode passed packet, candidate-pair,
directed-edge, ordering, and cycle parity on default/wide temple, sparse-100,
dense-128, and clipping-16 workloads. Representative full-rebuild samples:

| Mode | Temple default (ms) | Temple wide (ms) |
| --- | ---: | ---: |
| Python | 148.762 | 990.319 |
| Exact CPU, 1 thread | 162.825 | 542.233 |
| Projection CPU, 1 thread | 192.967 | 1165.303 |
| Broad phase CPU, 1 thread | 191.260 | 937.991 |
| All stages CPU, 1 thread | 163.397 | 677.075 |
| All stages CPU, 8 threads | 181.920 | 652.960 |

These are single observations, not stable performance estimates or a speedup
claim. Projection accelerated 3,524 polygons and fell back 333 times in the
default temple view, but accelerated only 8 and fell back 3,198 times in the
wide view; sparse/dense fixtures also triggered boundary-safe Python
recomputation, while the clipping fixture accelerated all 16 polygons.
Broad-phase candidates completed without fallback in these fixtures. The raw
report includes all modes, workload counters, stage samples, fallback
diagnostics, initialization, first use, and packing/reconstruction costs.
The focused regression run passed 94 tests; one unrelated world-selection
assertion was excluded because it expects the open-room host while the current
host selects the town world. Headless rendering and automated reload tests
passed; an interactive window/reload smoke was not run in this terminal
session, so no display behavior or FPS is claimed.

### Projection follow-up

The smoke results above predate a projection fix. In the interactive profiler,
Taichi projection was slower than Python even though its kernel took only about
2 ms. The causes were:

- Kernel results differed slightly in the last bits from Python because
  `x * focal / z` was used instead of Python's `scale = focal / z; x * scale`.
  Those differences made many polygons look like near-boundary ties, so they
  were projected again in Python.
- The near-boundary scan compared each polygon with the active list,
  O(n·active), and it also flagged exact ties.
- Back-face visibility was computed twice in Python.
- Reconstruction converted padded NumPy rows element by element, and then ran
  `clean_polygon` in Python.

The kernel now follows Python's operation order exactly. It also performs
back-face culling and `clean_polygon` with the same arithmetic order. Taichi
runs with `fast_math=False`, so no reassociation or FMA contraction is allowed.
Across 25 temple camera views, accelerated projection entries were bitwise
identical to Python, including points, camera points, depths, and culling.
Exact ties are therefore reproduced faithfully. The boundary safeguard now
recomputes only polygons whose bounds are distinct but within tolerance, using
an O(n log n) sort of unique bound values. Reconstruction converts only the
rows and columns that are needed.

In direct `project_packets` measurements on an 820×500 viewport, the result
ranged from 1.1× to 1.45× faster than Python. In a three-sample benchmark,
`profiling-output\taichi-projection-fix-smoke.json`, projection took:

- Temple default: 65.8 ms with Python, 64.8–66.3 ms with Taichi.
- Temple wide: 158.8 ms with Python, 134.8–142.8 ms with Taichi.

All parity checks passed. The remaining cost is per-entry Python work, which
neither backend can avoid: packing input arrays, building tuples, shading, and
creating entries. Expect at most a modest projection gain. The larger Taichi
wins remain broad phase and exact tests.

### Broad phase follow-up

When the broad phase used Taichi-projected entries, it took over 100 ms in the
interactive profiler. Its sweep kernel took only about 1 ms. Most of the time
went to the adapter's near-boundary safety scan, which compared every entry with
the active list, O(n·active). That scan took 118 ms of 140 ms at temple view
pitch 58.8, yaw -92.5, zoom 1.373. Screen bounds were also computed twice.

The scan now sorts the unique bound values on each axis, O(n log n). It
recomputes in Python only when distinct values lie within tolerance of each
other and at least one owner was Taichi-projected. The adapter passes its
bounds back to the sorter so they are not computed again. Packing and pair
reconstruction now use bulk list operations.

Across 25 views, candidate pairs matched exactly and no view fell back to
Python. In direct `generate_candidates` measurements:

- Profiler view: about 30 ms with Python, 11 ms with Taichi.
- Wide view: about 61 ms with Python, 27 ms with Taichi.

The remaining cost is Python work for each entry and each pair: extracting
bounds, packing them, and turning up to about 40,000 pairs back into tuples.
The sweep itself runs serially to keep Python's pair order, so it cannot be
parallelized further without changing the output order.

### Experimental Taichi Vulkan GPU

Runs exact tests on the Vulkan device using single precision:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-vulkan-float32
```

**Experimental:** single-precision tests have produced incorrect depth and
overlap decisions on some views, so objects may be drawn in the wrong order.
The benchmark passed its checks for the default temple view, but failed a
wide temple view; this mode is for visual experiments, not correctness.
The Intel UHD driver tested here reports no 64-bit shader float or integer
support; the double-precision Vulkan experiment failed to compile with
`Type u64 not supported`.

### Other profiling worlds

Replace `organic_frozen_temple_hot_reload_profiling.py` in any command with
one of these launchers in `Animation\ported_demos`:

- [Town](Animation/ported_demos/town_hot_reload_profiling.py)
- [Cave](Animation/ported_demos/cave_hot_reload_profiling.py)
- [Complex Cave](Animation/ported_demos/complex_cave_hot_reload_profiling.py)
- [Trippy Cave](Animation/ported_demos/trippy_cave_hot_reload_profiling.py)
- [Volcano Cave](Animation/ported_demos/volcano_cave_hot_reload_profiling.py)
- [Frozen Temple](Animation/ported_demos/frozen_temple_hot_reload_profiling.py)
- [Wizard Room](Animation/ported_demos/wizard_room_hot_reload_profiling.py)

All use the same backend options. `--no-reuse-camera-transforms` is a
separate CPU projection comparison, not another Taichi backend.

### Face-attached mesh edges and `--legacy-mesh-edges`

Mesh grid and accent edges are now drawn face-attached, which skips the line
occlusion stage for them. This is a CPU drawing change, independent of the
Taichi backends. Add `--legacy-mesh-edges` to any launcher, alone or with Taichi
options, to draw those edges the old way for comparison:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --legacy-mesh-edges
```

Commands for each world that uses the new edges, with the fastest Taichi stages.
Run the first command of a pair for the new face-attached edges and the second
for the old line-occluded edges:

**Town** (hill grid, roof, boulder, and floating-island edges):

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --taichi-projection --taichi-broad-phase
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --legacy-mesh-edges
```

**Complex Cave** (rock edges):

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\complex_cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\complex_cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --legacy-mesh-edges
```

**Volcano Cave** (rock edges):

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\volcano_cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\volcano_cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --legacy-mesh-edges
```

Both caves ship with `MESH_EDGES_ENABLED = False`, so their rock edges are
hidden and the two commands look and perform the same. To see the difference,
set `MESH_EDGES_ENABLED = True` in
[the complex cave world](Animation/ported_demos/complex_cave_hot_reload_world.py)
or [the volcano cave world](Animation/ported_demos/volcano_cave_hot_reload_world.py)
and press **Reload world**.

**Wizard Room** (floor battle grid):

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\wizard_room_hot_reload_profiling.py --taichi-projection --taichi-broad-phase
```

The wizard-room grid is drawn as utility lines, not mesh edges, so
`--legacy-mesh-edges` does not change it. To compare, set
`FLOOR_GRID_ENABLED = False` in
[the open-room world](Animation/ported_demos/open_room_hot_reload_world.py) and
press **Reload world**.

Drop `--taichi-projection --taichi-broad-phase` from any command for the plain
Python baseline.

At yaw −35°, pitch 55°, zoom 1.0 and 1100×700, the town's line occlusion
dropped from 156 ms to 0.2 ms and its total rebuild from 205 ms to 47 ms. See
[Comparing styled mesh edges](README.md#comparing-styled-mesh-edges) for the
cave numbers and caveats.

## Lakeside hillside town

This separate world exercises sloped terrain and face-attached mesh edges
without changing the original town:

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py --taichi-projection --taichi-broad-phase
```

Run one mode at a time. The [world definition](Animation/ported_demos/hillside_town_hot_reload_world.py)
contains three long traverses with squared-off hairpins, a gentler road grade,
adjoining level house terraces, an 80-by-80 corner lake, and
world-owned transparent tree/shrub sprites. Arrow keys follow the land mesh;
water, buildings, and tree trunks block movement. Edit feature switches and
press **Reload world** to compare geometry groups. Add `--legacy-mesh-edges`
to compare the terrain grid and roof edges with standalone occluded lines.
Billboards retain Python projection. No Taichi speedup is claimed for this
new workload.

## Accelerating demos on laptop

Choose one command for each demo. Taichi uses all three CPU stages with up
to eight threads in `.venv-taichi`; Julia uses its full pipeline in the
separate `.venv-julia`, with one thread by default. Run one at a time; close
the current demo before starting another. See [Julia setup and results](JULIA_PIPELINE.md).

**Town**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --julia-pipeline --julia-static-cache
# Julia 8 threads
.\.venv-julia\Scripts\python.exe Animation\ported_demos\town_hot_reload_profiling.py --julia-pipeline --julia-threads 8
```

**Lakeside Hillside Town**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py --julia-pipeline --julia-static-cache
# Julia 8 threads
.\.venv-julia\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py --julia-pipeline  --julia-threads 8
```

**Cave**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\cave_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\cave_hot_reload_profiling.py --julia-pipeline --julia-static-cache
```

**Complex Cave**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\complex_cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\complex_cave_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\complex_cave_hot_reload_profiling.py --julia-pipeline --julia-static-cache
```

**Trippy Cave**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\trippy_cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\trippy_cave_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\trippy_cave_hot_reload_profiling.py --julia-pipeline --julia-static-cache
```

**Volcano Cave**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\volcano_cave_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\volcano_cave_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\volcano_cave_hot_reload_profiling.py --julia-pipeline --julia-static-cache
```

**Frozen Temple**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\frozen_temple_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\frozen_temple_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\frozen_temple_hot_reload_profiling.py --julia-pipeline --julia-static-cache
```

**Organic Frozen Temple**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --julia-pipeline --julia-static-cache
# Julia 8 threads
.\.venv-julia\Scripts\python.exe Animation\ported_demos\organic_frozen_temple_hot_reload_profiling.py --julia-pipeline --julia-threads 8
```

**Wizard Room**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\wizard_room_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\wizard_room_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\wizard_room_hot_reload_profiling.py --julia-pipeline --julia-static-cache
# Julia 8 threads
.\.venv-julia\Scripts\python.exe Animation\ported_demos\wizard_room_hot_reload_profiling.py --julia-pipeline --julia-threads 8
```

**Throne Room**

```powershell
# Taichi
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --taichi-projection --taichi-broad-phase --taichi-exact-tests --taichi-cpu-threads 8
# Julia
.\.venv-julia\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --julia-pipeline
# Julia with static cache
.\.venv-julia\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --julia-pipeline --julia-static-cache
# Julia 8 threads
.\.venv-julia\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --julia-pipeline --julia-threads 8
```

Add `--julia-threads 8` to a Julia command to try eight threads instead;
this is not necessarily faster, and Ctrl-C will not raise `KeyboardInterrupt`
with multiple Julia threads, so close the window instead. Julia startup and
first-frame compilation take a few seconds.

Add `--julia-static-cache` to a Julia command to try the optional static scene
cache. It cannot be combined with `--legacy-mesh-edges`; see
[Julia cache commands and measurements](JULIA_PIPELINE.md#commands).

Eight Taichi threads is a maximum thread count, not a guarantee of higher performance.
Unsupported work and fallbacks still run in Python; check the profiling panel
for actual backend coverage and compare matched views before judging speed.

## Example performance ranking

On November 29, 2026, the headless comparison ran on this Windows machine
with Python 3.11.9, Taichi 1.7.4 and Intel UHD Graphics. The fixed Organic
Frozen Temple view used a 900 x 600 viewport, yaw 0 degrees, pitch 52 degrees,
zoom 3.5, 333 projected entries, and **2,760 candidate pairs**. Each mode
used 10 measured samples and two warmups after an initial parity check.
Lower elapsed time is better.

| Rank in this run | Mode | Median exact stage | P95 exact stage | Correctness on this view |
| --- | --- | ---: | ---: | --- |
| 1 | Taichi CPU, one thread | 8.89 ms | 10.85 ms | Passed |
| 2 | Taichi CPU, up to eight threads | 9.51 ms | 11.67 ms | Passed |
| 3 | Taichi Vulkan, float32 | 11.72 ms | 13.68 ms | Passed here; failed elsewhere |
| 4 | Python baseline | 110.73 ms | 146.61 ms | Reference |

These are **warm exact-stage wall times**, including packing, dispatch,
synchronization, fallback handling and edge collection as applicable. They
exclude scene collection, projection, broad phase, parity checks, graph
ordering, and drawing. They are **not full-rebuild times, GPU-only compute
times, or FPS**. Each Taichi mode processed all 2,760 pairs without Python
fallback; the resulting 575 edges and cycle state matched Python. GPU depth
checks used a looser tolerance than the double-precision CPU checks. Passing
these finite checks does not prove correctness in every scene.

The first exact-stage calls, which include compilation, took approximately
2.04 seconds for one-thread CPU, 2.50 seconds for eight-thread CPU, and
1.68 seconds for Vulkan; initialization was measured separately. Startup and
the first rebuild should not be confused with the warm numbers above.

The order is **not universal**. A separate 10-sample run on the wide temple
view (zoom 0.25, 35,823 pairs) measured 119.46 ms for one-thread CPU and
95.67 ms for eight-thread CPU; both passed the checks without fallback.
Vulkan failed its depth comparison on that wide view, so it has no valid
wide-view ranking. In the same separate run at default zoom, eight threads
also ranked ahead of one, unlike the table above. System load and workload
size affect timings; repeat measurements before drawing conclusions.

The local raw reports are saved under the gitignored `profiling-output`
directory as `taichi-mode-comparison-20261129.json` and
`temple-cpu-threads-20261129-1315.json`; they are not distributed with the
repository.

### Repeat the matched default-view comparison

Close interactive renderers and other tests or benchmarks first. The runner
checks depth decisions, directed edges, ordering and cycles before accepting
results. It refuses to overwrite an existing report; choose a fresh filename.

```powershell
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\benchmark_taichi_exact.py --gpu vulkan --gpu-float32 --case temple-yaw0-zoom3.5 --threads 8 --samples 10 --warmups 2 --output profiling-output\taichi-mode-comparison-new.json
```

To compare CPU modes on the wider view, omit the GPU flags and use
`--case temple-yaw0-zoom0.25`. The runner prints progress and writes the JSON
report only after all selected modes complete successfully.

## Compare in the interactive profiler

Use the same world, window size, camera position, zoom, and feature flags for
each mode. Let the initial compilation finish, then click **Reset rolling
window** and make comparable camera movements. Compare the `exact_tests` and
`total_rebuild` timings, not only the exact stage. The panel shows actual
`python`, `taichi`, or `mixed` backend counts, fallback counts, initialization
and first-use times, plus the eight-thread or Vulkan diagnostic.

Unsupported pairs may fall back to Python individually. If a recognized
Taichi initialization or runtime failure occurs, the profiler reports the
failure and falls back to Python; check the actual backend and pair counts
before interpreting results. Vulkan timing includes transfers and
synchronization and is not an isolated GPU measurement.
