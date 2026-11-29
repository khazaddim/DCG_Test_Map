# Taichi demo modes and performance

This guide compares the interactive Organic Frozen Temple profiling modes.
Commands assume Windows PowerShell, the repository root, and the existing
`.venv-taichi` environment with Taichi, NumPy, and DearCyGui installed.

The renderer projects the scene on the CPU and uses exact polygon-overlap
and depth tests to build ordering constraints. Taichi accelerates **only those
exact tests**, not the whole renderer. Its CPU modes use double precision;
the experimental Vulkan mode uses single precision.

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
threads are busy. Other positive counts are accepted; the option requires
`--taichi-exact-tests` and cannot be combined with Vulkan.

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

All use the same backend options. `--no-reuse-camera-transforms` is a
separate CPU projection comparison, not another Taichi backend.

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
