# Change: Experiment with a Julia render pipeline

## Why

The Taichi work accelerated projection/clipping, sweep-and-prune candidate
generation, and exact overlap tests, each as a separate stage. Each stage still
packs Python objects into arrays and rebuilds Python results, and topological
ordering, styled-edge ownership, and line occlusion still run in Python. The
face-attached mesh-edge change cut line-occlusion cost, but did not remove it.

A Julia experiment tests a different approach. Pack the scene once, run every
numeric stage from projection to the final draw order in compiled,
multithreaded Julia, and return a single command buffer to Python. The
experiment shows whether removing per-stage crossings and the remaining Python
stages beats selective Taichi acceleration.

## What Changes

- **Julia pipeline package.** A Julia package in the repository implements
  projection and near-plane/viewport clipping, face-edge projection, broad
  phase, exact overlap/depth tests, topological ordering with the current
  tie-breaks and cycle handling, styled-edge ownership, and line occlusion.
  - It uses `Float64` and the Python renderer's epsilons and boundary rules.
- **Parallel stages.** Parallelize the independent work that paid off with
  Taichi: per-packet projection and clipping, bounds and candidate generation,
  per-pair exact tests, and per-line occlusion. Keep ordering deterministic.
  The worker count is chosen at startup, and one thread is the reference mode.
- **Python bridge.** An opt-in renderer backend loads the package in-process
  with `juliacall`/`PythonCall.jl`. It packs collected packets into contiguous
  arrays and calls Julia once per rebuild. It then emits DearCyGui nodes from the
  returned command buffer.
  - Scene collection, world modules, hot reload, and DCG node creation stay in
    Python.
  - Images, streams, text, and billboards are still projected in Python, but
    they join the Julia ordering as pre-projected entries.
- **Launcher options.** The shared profiling host gains `--julia-pipeline` and
  `--julia-threads N`. They cannot be combined with Taichi stage options. Without
  them, every launcher behaves as it does today.
- **Profiling and evidence.** Telemetry reports the Julia stages, threads,
  first-call compilation, and packing/unpacking time. A headless benchmark
  compares Python, Taichi 1/8 threads, and Julia 1/8 threads on the same worlds
  and cameras, with parity checks.
- **Environment.** Use a separate `.venv-julia` with Python 3.14 and a pinned
  Julia project environment. The machine has Julia 1.13.4 installed, and its
  Python 3.14 venv has DearCyGui 0.1.8, NumPy, and juliacall 0.9.37. juliapkg
  requires Julia 1.10.3–1.11 for this Python (juliacall's lower bound, plus an
  `OpenSSL_jll` upper bound), so 1.13.4 is outside the range. Evidence was
  collected on both 1.13.4 and an in-range Julia 1.11.9, with matching
  parity and speedups. Setup for other machines is documented in
  `JULIA_PIPELINE.md`.

## Capabilities

### New Capabilities

- `julia-render-pipeline`: Opt-in in-process Julia execution of the numeric
  render pipeline, from packed packets to an ordered draw-command buffer. It has
  deterministic parity with the Python renderer, configurable threading,
  explicit fallback, and comparative profiling.

### Modified Capabilities

None. The Python and Taichi paths are unchanged and remain the defaults.

## Impact

- New `julia/DcgRenderPipeline/` (`Project.toml`, `Manifest.toml`, `src/`). Its
  parity tests are Python tests (`tests/test_julia_render_pipeline.py`) because
  the reference is the Python renderer; there is no separate Julia test suite.
- New Python adapter `Animation/ported_demos/julia_pipeline_backend.py` and a
  small hook in `Animation/draw_in_window_3d_framework/renderer.py`, so a full
  pipeline backend can replace projection through line-occlusion preparation.
- `Animation/ported_demos/town_hot_reload_profiling.py`: the new options, and
  their conflicts with Taichi options.
- Profiling telemetry/panel fields, a headless benchmark script, and tests under
  `tests/` that skip when Julia is unavailable.
- New optional dependency `juliacall`, used only in `.venv-julia`.
- Documentation: `README.md` and a `JULIA_PIPELINE.md` covering setup, commands,
  and results.
- This is an experiment, not a decision to replace Python or Taichi.
