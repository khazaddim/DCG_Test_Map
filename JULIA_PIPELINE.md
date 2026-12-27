# Julia render pipeline (experiment)

An opt-in backend that packs the collected scene once, runs projection, clipping, broad phase, exact
overlap tests, topological ordering, styled-edge ownership and line occlusion in a single Julia call, and
hands the ordered result back to the existing Python code, which draws it. Python and Taichi remain the
defaults; this is an experiment, not a decision to replace either.

The OpenSpec change is [experiment-julia-render-pipeline](openspec/changes/experiment-julia-render-pipeline/design.md).

## Findings

All numbers are the **median full headless rebuild** (scene collection through publication and cleanup) of
10 samples after 3 warm-ups. **They are not frame rates.** Every Julia mode matched the Python renderer
bit for bit on every case.

Each backend is compared with the Python baseline measured **in its own virtual environment**: Taichi runs
in `.venv-taichi` (Python 3.11.9) and Julia in `.venv-julia` (Python 3.14.0), and the two cannot share a
process. Compare the speedup columns, not absolute milliseconds across environments.

### Speedup over each backend's own Python baseline

| Workload | Julia 1.13.4, 1 thread | Julia 1.13.4, 8 threads | Julia 1.11.9, 1 thread | Julia 1.11.9, 8 threads | Taichi all-stages, 1 thread | Taichi all-stages, 8 threads | Best single Taichi mode |
|---|---|---|---|---|---|---|---|
| temple-default | 1.96x | 1.94x | 1.92x | 1.85x | 1.09x | 1.12x | 1.38x (exact-cpu-8t) |
| temple-wide | 5.63x | 5.70x | 5.98x | 6.08x | 2.33x | 2.50x | 2.64x (projection-exact-cpu-8t) |
| sparse-100 | 4.60x | 4.13x | 4.52x | 4.01x | 1.12x | 1.17x | 1.82x (exact-cpu-8t) |
| dense-128 | 57.07x | 75.29x | 58.10x | 75.83x | 12.62x | 15.88x | 15.88x (all-stages-cpu-8t) |
| clipping-16 | 2.07x | 1.60x | 1.81x | 1.52x | 0.39x | 0.40x | 0.71x (exact-cpu-8t) |
| throne-room | 5.01x | 4.99x | 4.60x | 4.95x | 3.05x | 3.21x | 3.21x (all-stages-cpu-8t) |
| town | 3.87x | 4.22x | 4.32x | 4.38x | 2.19x | 2.25x | 2.25x (all-stages-cpu-8t) |
| complex-cave | 5.74x | 5.49x | 5.97x | 5.77x | 1.20x | 1.21x | 1.28x (projection-exact-cpu-8t) |
| volcano-cave | 19.23x | 20.06x | 21.24x | 20.53x | 1.08x | 1.12x | 1.12x (all-stages-cpu-8t) |

- Julia is faster than its Python baseline on every case: about 2x on light frames (temple-default,
  clipping-16), 4-6x on the typical worlds, about 20x on volcano-cave and 57-76x on dense-128, where
  Python's exact tests dominate.
- Taichi's best mode is 1.1-3.2x on the worlds and the temple, 15.9x on dense-128, and **slower than Python**
  on clipping-16 (0.39-0.71x in every mode).
- The two Julia versions give broadly similar speedups (see
  [Julia versions](#julia-versions-and-the-compatibility-range)).

### Absolute medians (ms), Julia 1.13.4 and Taichi reports

| Workload | Python 3.14 | Julia 1 thread | Julia 8 threads | Python 3.11 | Taichi all-stages, 8 threads |
|---|---|---|---|---|---|
| temple-default | 67.80 | 34.61 | 35.25 | 78.26 | 70.04 |
| temple-wide | 384.81 | 68.35 | 66.15 | 428.49 | 171.30 |
| sparse-100 | 5.22 | 1.14 | 1.22 | 5.50 | 4.71 |
| dense-128 | 164.64 | 2.88 | 2.20 | 181.50 | 11.43 |
| clipping-16 | 0.77 | 0.37 | 0.51 | 0.75 | 1.87 |
| throne-room | 85.51 | 17.08 | 17.50 | 91.27 | 28.45 |
| town | 21.38 | 5.52 | 5.17 | 23.95 | 10.65 |
| complex-cave | 131.22 | 22.88 | 22.83 | 147.43 | 121.44 |
| volcano-cave | 1488.10 | 77.39 | 75.25 | 1722.91 | 1540.62 |

The Julia 1.11.9 runs were made later with the laptop on battery, and everything in them is about twice as
slow, Python baseline included (volcano-cave Python 3031 ms against 1488 ms). Only their ratios are
comparable, which is why they appear in the speedup table and not here.

### Where the time goes

The Julia kernels are rarely the bottleneck. Python-side work (collecting the scene, packing, unpacking the
result, creating DearCyGui nodes) is most of each rebuild. Medians in ms for Julia 1.13.4, 1 thread:

| Workload | Scene collection | Pack | Julia call | Unpack | Node creation | Total rebuild | Julia call share | Python-side share |
|---|---|---|---|---|---|---|---|---|
| temple-default | 22.20 | 8.40 | 0.72 | 2.25 | 0.40 | 34.61 | 2 % | 96 % |
| temple-wide | 22.14 | 8.57 | 5.08 | 21.10 | 3.54 | 68.35 | 7 % | 81 % |
| sparse-100 | 0.25 | 0.17 | 0.07 | 0.43 | 0.11 | 1.14 | 6 % | 84 % |
| dense-128 | 0.31 | 0.21 | 1.21 | 0.50 | 0.47 | 2.88 | 42 % | 51 % |
| clipping-16 | 0.04 | 0.04 | 0.02 | 0.13 | 0.06 | 0.37 | 6 % | 74 % |
| throne-room | 2.93 | 1.77 | 0.94 | 4.48 | 5.97 | 17.08 | 6 % | 89 % |
| town | 1.18 | 0.70 | 0.29 | 2.01 | 0.94 | 5.52 | 5 % | 87 % |
| complex-cave | 11.54 | 4.09 | 1.07 | 4.30 | 0.88 | 22.88 | 5 % | 91 % |
| volcano-cave | 25.45 | 9.04 | 6.11 | 22.76 | 4.19 | 77.39 | 8 % | 79 % |

Shares are each part's median divided by the total median, so they are approximate: the per-part medians do
not add up exactly to the total median (publication, cleanup and sample-to-sample variation make up the
rest). "Python-side" is collection + pack + unpack + node creation. The Julia call is 2-8 % of the rebuild
on every case except dense-128, where Python's exact tests were the cost Julia removed and its call is still
42 %. Three consequences:

- **Eight threads barely help the total.** Julia's kernel time does improve (volcano-cave 6.11 to 4.19 ms,
  dense-128 1.21 to 0.49 ms, temple-wide 5.08 to 3.57 ms), but it is too small a share to move the total.
  On light frames eight threads is slightly slower (clipping-16 Julia call 0.02 to 0.11 ms, total 0.37 to
  0.51 ms), presumably because thread dispatch costs more than the work it splits. Use one thread unless the
  world is dominated by exact tests, as dense-128 is (2.88 to 2.20 ms).
- **Unpacking is the largest bridge cost on the heavy worlds** (21-23 ms on temple-wide and volcano-cave,
  against 8-9 ms for packing), and scene collection is the largest single part there (22-25 ms on the temple
  and volcano-cave). Collection is existing Python code that this experiment does not change.
- **The next gains are in Python, not Julia.** Ideas the data points to, none of them tried: cache packed
  static geometry per scene generation, avoid rebuilding unchanged `WorldRenderPacket`s, and materialize
  entries lazily from the returned buffers.

### Cold start (paid once per process)

| Julia | Runtime init | First call, including JIT |
|---|---|---|
| 1.13.4, 1 thread | 2.4 s | 3.5 s |
| 1.13.4, 8 threads | 2.4 s | 2.6 s |
| 1.11.9, 1 thread (on battery) | 5.4 s | 8.3 s |
| 1.11.9, 8 threads (on battery) | 5.1 s | 8.4 s |

Taichi's runtime init was 0.13-0.5 s; its report does not record first-call JIT time. A PackageCompiler
sysimage might reduce Julia's compilation cost; this was not measured and is out of scope.

## Setup

1. **Julia.** Install Julia 1.11.x (inside juliacall's range, see below) and put it on `PATH`, or set
   `PYTHON_JULIAPKG_EXE` to its `julia.exe`. If neither is found the launcher also looks in
   `%LOCALAPPDATA%\Programs\Julia-*\bin`.
2. **Python environment.**
   ```powershell
   py -3.14 -m venv .venv-julia
   .\.venv-julia\Scripts\python.exe -m pip install dearcygui==0.1.8 numpy juliacall pytest
   ```
   This environment used dearcygui 0.1.8, numpy 2.5.5 and juliacall 0.9.37. `pytest` is only needed for the
   tests. Do not install Taichi here; it belongs in `.venv-taichi` (Python 3.11.9, taichi 1.7.4,
   numpy 2.4.6, dearcygui 0.1.8), which this experiment leaves untouched.
3. **First start.** juliapkg resolves `PythonCall` and dev-installs `julia\DcgRenderPipeline` from
   `julia\juliapkg.json`. This needs the network and takes 7-14 s. Later starts take about 2-5 s (see
   [cold start](#cold-start-paid-once-per-process)).

### Julia versions and the compatibility range

juliacall 0.9.37 plus Python 3.14's OpenSSL 3.0 limit juliapkg to **Julia 1.10.3 - 1.11**: juliacall asks
for `^1.10.3`, and `OpenSSL_jll = "<=python"` adds an upper bound because Julia 1.12 and later ship
OpenSSL_jll 3.5. On Julia 1.13.4 juliapkg prints `1.13.4 but 1.10.3 - 1.11 is required` and
`Ignoring incompatible compat entry OpenSSL_jll = "~3.0"`; these are the same mismatch.

- **Julia 1.11.9** (inside the range): all 59 tests in `tests\test_julia_render_pipeline.py` pass, including
  the 1-thread and 8-thread identity checks, and both of its benchmark reports pass parity. juliapkg
  downloaded this version into `.venv-julia\julia_env\pyjuliapkg\install` (about 1 GB) during first setup,
  before the backend selected the system Julia; point `PYTHON_JULIAPKG_EXE` at its `bin\julia.exe` to use it.
- **Julia 1.13.4** (outside the range): the same tests and benchmarks pass. This is the version of the
  headline numbers. Nothing in the pipeline loads OpenSSL, so the mismatch has had no visible effect, but
  juliacall does not support it.

The launcher prints the detected Julia version and thread count at startup, and a warning when the version
is outside the range juliapkg requires.

**juliapkg state.** juliapkg records the executable it chose in
`.venv-julia\julia_env\pyjuliapkg\meta.json` and re-resolves (7-14 s, network) whenever that changes. Two
things trigger it: switching between Julia versions, and importing `juliacall` before the backend has set
`PYTHON_JULIAPKG_EXE` and `PYTHON_JULIACALL_THREADS`. That is why `tests\test_julia_render_pipeline.py` checks
for `juliacall` with `find_spec` instead of importing it. Import `juliacall` yourself only after
constructing `JuliaRenderPipeline`.

## Commands

Launch the interactive profiler with the Julia pipeline (any `*_hot_reload_profiling.py` host that uses
`town_hot_reload_profiling` accepts the flags):

```powershell
.\.venv-julia\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --julia-pipeline
.\.venv-julia\Scripts\python.exe Animation\ported_demos\throne_room_hot_reload_profiling.py --julia-pipeline --julia-threads 8
```

To try the experimental static input cache, add `--julia-static-cache`:

```powershell
.\.venv-julia\Scripts\python.exe Animation\ported_demos\hillside_town_hot_reload_profiling.py --julia-pipeline --julia-static-cache
```

The cache uses scene membership and supported built-in object change
notifications instead of inspecting all static objects on every rebuild.
Direct field assignments, including avatar movement and visibility changes,
notify every containing scene. Mesh edge-style mappings created during mesh
construction also notify on ordinary in-place edits. A changed cached object
is collected dynamically thereafter. Unsupported objects, camera-dependent
billboards, untrackable nested values, and externally assigned mutable
edge-style mappings use a safe dynamic path. Custom scene subclasses and
shallow-copied scenes with shared membership also use the dynamic path.

The cache reuses packed buffers when the dynamic geometry has a compatible
layout and otherwise repacks. The option requires `--julia-pipeline` and cannot
be combined with `--legacy-mesh-edges`. Camera projection, sorting, output
reconstruction, and node creation still occur on each rebuild. Viewport redraw
invalidation is still required after application-side mutations.

Compare matching headless motion workloads by running these sequentially:

```powershell
.\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --mode julia --case hillside-town --case town --samples 10 --warmups 3 --julia-threads 1 --motion --output profiling-output\julia-motion-uncached.json
.\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --mode julia --case hillside-town --case town --samples 10 --warmups 3 --julia-threads 1 --motion --julia-static-cache --output profiling-output\julia-motion-cached.json
```

The motion sequence moves the avatar and rotates the camera; each measured
configuration is checked against an independently collected Python reference
outside the timed interval. These are headless rebuild timings, not FPS. Use
new output filenames for repeated runs; the benchmark refuses to overwrite.

### Notification-cache demo comparison

On December 6, 2026, the notification-based cache was compared with uncached
Julia on the ten demo worlds, using Python 3.14.0, Julia 1.13.4, one Julia
thread, a 900 x 600 viewport, ten samples after three warmups, and the camera
and avatar motion workload. The sequential runs passed parity on every demo:

| World | Packets | Uncached median | Cached median | Reduction |
|---|---:|---:|---:|---:|
| Town | 1,068 | 52.88 ms | 48.71 ms | 7.9% |
| Hillside town | 445 | 32.22 ms | 14.71 ms | 54.4% |
| Cave | 1,506 | 36.12 ms | 6.03 ms | 83.3% |
| Complex cave | 2,760 | 53.72 ms | 16.56 ms | 69.2% |
| Trippy cave | 4,786 | 81.57 ms | 31.55 ms | 61.3% |
| Volcano cave | 6,196 | 149.66 ms | 90.36 ms | 39.6% |
| Frozen temple | 5,224 | 84.10 ms | 25.63 ms | 69.5% |
| Organic frozen temple | 5,504 | 88.47 ms | 28.59 ms | 67.7% |
| Wizard room | 668 | 16.07 ms | 11.89 ms | 26.0% |
| Throne room | 941 | 39.86 ms | 23.89 ms | 40.1% |

For example, Volcano's median collection fell from 50.73 to 0.17 ms and
packing from 19.20 to 0.18 ms; Organic Frozen Temple's collection fell from
45.65 to 0.14 ms and packing from 16.43 to 0.18 ms. Reconstruction remained
substantial (Volcano: 58.87 versus 63.40 ms). Other preliminary comparisons
also improved all ten demos, but varied considerably; the Town reduction was
40.3% and 43.1% in two earlier comparisons, versus 7.9% above. These headless
rebuild timings are not interactive FPS or a guarantee of improvement. Julia
1.13.4 is outside juliacall's supported range described above.

The final raw reports are `profiling-output\julia-notify-verified-uncached-20261206.json`
and `profiling-output\julia-notify-verified-cached-20261206.json` (gitignored).
Reproduce the all-demo comparison with new output names; run the commands
sequentially:

```powershell
.\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --mode julia --case town --case hillside-town --case cave --case complex-cave --case trippy-cave --case volcano-cave --case frozen-temple --case organic-frozen-temple --case wizard-room --case throne-room --samples 10 --warmups 3 --julia-threads 1 --motion --output profiling-output\julia-all-uncached.json
.\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --mode julia --case town --case hillside-town --case cave --case complex-cave --case trippy-cave --case volcano-cave --case frozen-temple --case organic-frozen-temple --case wizard-room --case throne-room --samples 10 --warmups 3 --julia-threads 1 --motion --julia-static-cache --output profiling-output\julia-all-cached.json
```

`--julia-pipeline` conflicts with every `--taichi-*` option and with `--no-reuse-camera-transforms`;
`--julia-threads` needs `--julia-pipeline` and a value of at least 1. The profiling panel shows a Julia block
(thread count, Julia and Python packet counts, pack, Julia and unpack time, init and first-call time) or, after
a fallback, the reason.

Tests in the Julia environment:

```powershell
.\.venv-julia\Scripts\python.exe -m pytest tests -q -p no:cacheprovider
```

Benchmarks. Julia fixes its thread count per process, so run one process per count; each report includes its
own Python baseline. The output file must not exist.

```powershell
.\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --samples 10 --warmups 3 --julia-threads 1 --case temple-default --case temple-wide --case sparse-100 --case dense-128 --case clipping-16 --case throne-room --case town --case complex-cave --case volcano-cave --output profiling-output\final-julia-1t.json
.\.venv-julia\Scripts\python.exe Animation\ported_demos\benchmark_julia_pipeline.py --samples 10 --warmups 3 --julia-threads 8 --case temple-default --case temple-wide --case sparse-100 --case dense-128 --case clipping-16 --case throne-room --case town --case complex-cave --case volcano-cave --output profiling-output\final-julia-8t.json
.\.venv-taichi\Scripts\python.exe Animation\ported_demos\benchmark_taichi_stages.py --samples 10 --warmups 3 --case temple-default --case temple-wide --case sparse-100 --case dense-128 --case clipping-16 --case throne-room --case town --case complex-cave --case volcano-cave --mode python --mode exact-cpu-8t --mode projection-exact-cpu-8t --mode all-stages-cpu-1t --mode all-stages-cpu-8t --output profiling-output\final-taichi.json
```

Merge (runs under either venv). Each backend is compared with the baseline in its own report; the markdown
has per-workload medians and nearest-rank P95, cold start, and the pack / Julia / unpack split:

```powershell
.\.venv-julia\Scripts\python.exe Animation\ported_demos\merge_pipeline_reports.py --report profiling-output\final-taichi.json --report profiling-output\final-julia-1t.json --report profiling-output\final-julia-8t.json --markdown profiling-output\final-merged.md --output profiling-output\final-merged.json
```

Reports live under the gitignored `profiling-output\`; the tables above are the committed record. To
benchmark another Julia version, set `PYTHON_JULIAPKG_EXE` first. Run one benchmark at a time and keep the
machine on mains power; the 1.11.9 runs show how much the power state alone changes absolute times.

## Method

- **Machine:** Intel Core i7-12850HX, 24 logical / 16 physical cores, Windows 11 (build 26200). The Julia
  1.13.4 runs were plugged in and the Julia 1.11.9 runs were on battery; the Taichi run's power state was not
  recorded, so compare speedups rather than absolute milliseconds.
- **Code:** commit `945ec5d` plus the uncommitted changes of this experiment.
- **Workloads** (defined in `benchmark_taichi_stages.py`; the first five use their own viewports, the worlds
  use 900 x 600): `temple-default` and `temple-wide` are the organic frozen temple at zoom 3.5 and 0.25;
  `sparse-100` is the profiling fixture with 100 faces and no lines; `dense-128` is 128 quads on the same
  screen rectangle at slightly different depths; `clipping-16` is 16 quads, half of which cross the near
  plane; `throne-room`, `town`, `complex-cave` and `volcano-cave` are the ported worlds at yaw 37, pitch 35,
  zoom 1.
- **Measured:** a complete headless retained-renderer rebuild through publication and cleanup, including node
  creation. Nothing is drawn to a screen.
- **Statistics:** 10 samples after 3 warm-ups; the tables use the median. P95 is nearest-rank, which with 10
  samples is the maximum. Raw samples are in the JSON reports.
- **Parity:** before timing, each workload is compared with the Python reference, and the run aborts on any
  difference or backend fallback.

## Parity evidence

Julia output equals the Python renderer's output exactly (entry order, rejections, clip topology, candidate
pairs, directed edges, cycle flag, styled-edge owners, visible segments and numeric values), not merely within
the specified tolerance. CPython 3.12+ sums floats with Neumaier compensation and Julia mirrors that; the
per-frame trigonometry is computed in Python and passed in.

- **Every benchmark case.** Before timing, `benchmark_julia_pipeline.py` compares each workload with the
  Python reference and aborts on any difference or on a backend fallback. All 9 cases passed at both thread
  counts on both Julia versions.
- **Committed tests**, `tests\test_julia_render_pipeline.py` (59 tests, passing on Julia 1.13.4 and 1.11.9):
  a mixed scene (solids, styled boxes, images, billboards, text, streams, lines) over a grid of cameras with
  and without the coplanar filter, including near-plane cases and a forced ordering cycle; five ported worlds
  at two cameras each; six seeds of fuzzed degenerate and boundary polygons; a tampered result that the
  comparison must detect; and a subprocess check that 1 and 8 Julia threads produce identical output on four
  worlds. `tests\test_pipeline_backend_hook.py` covers the renderer hook, fallback, launcher and merger.
- **Wider one-off runs during development** (not committed as a script): ten ported worlds at four cameras
  each at 1 and 8 threads, 144 mixed-scene camera and coplanar configurations, and larger fuzz seeds, all
  identical to Python.
- `Animation\ported_demos\julia_pipeline_parity.py` holds the comparison helpers and prints a digest per
  world, so output from different thread counts or processes can be compared.

## Limitations

- **Thread ownership.** The backend must be called from the thread that created it. With one Julia thread a
  call from another Python thread deadlocks inside PythonCall; with four it worked. `run` raises
  `JuliaThreadError` instead, and the renderer falls back to Python with the reason shown. A host that
  renders from a different thread than the one that created the backend will therefore fall back.
- **Permanent fallback.** Any exception inside the backend disables it for the rest of the session and the
  frame renders in Python. A backend that returns `None` for a frame (for example an unsupported sorter)
  falls back for that frame only.
- **Ctrl-C.** With more than one Julia thread the backend sets `PYTHON_JULIACALL_HANDLE_SIGNALS=yes`,
  which JuliaCall documents as stopping Ctrl-C from raising `KeyboardInterrupt`. The launcher warns about
  this; close the window instead.
- **Occlusion cost.** Line occlusion is O(lines x occluders) with a bounding-box prefilter. It took under
  0.2 ms on every case except volcano-cave (1.42 ms at 1 thread, 0.51 ms at 8), but it is not designed for
  much larger line counts.
- **Taichi report.** It records no first-call JIT time, and it lists no package versions (see Setup).
- **Intermittent crash, not reproduced.** One access violation was seen once while several Julia processes
  ran concurrently in separate shells. It did not recur in repeated clean runs, and the benchmark and test
  runs above were sequential.
- **Pre-existing failures.** Three tests fail identically at HEAD without these changes:
  `test_demo_11_marks_road_and_water_surfaces_as_non_occluding_decoration`,
  `test_selected_open_room_world_has_a_complete_reload_bundle` and
  `test_reloading_wall_switches_replaces_geometry_collisions_and_flag_snapshot`.
