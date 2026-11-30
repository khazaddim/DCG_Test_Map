# Design

## Context

`CpuRenderer3D.render` runs these stages:

```text
scene collection → projection/clipping → OverlapDepthSorter
(broad phase → exact tests → topological ordering) → line occlusion → DCG node creation
```

Taichi can accelerate projection for solid polygons, broad phase, and exact
tests. Each Taichi stage packs, launches, and reconstructs separately. Collection,
ordering, styled-edge ownership, line occlusion, and node creation remain
Python. Face-attached mesh edges skip line occlusion, but `Line3D`,
`Polyline3D`, and legacy edges still use it. Camera-transform reuse is on by
default.

## Goals / Non-Goals

**Goals:**

- Run every numeric stage from projection through line-occlusion preparation in
  Julia, with one Python→Julia call per rebuild.
- Parallelize the stages where Taichi showed benefit, plus line occlusion, while
  matching Python output and ordering.
- Compare Python, Taichi, and Julia fairly, including packing, compilation, and
  node creation.

**Non-Goals:**

- Rewriting scene collection, world modules, hot reload, the UI, or DearCyGui
  node creation in Julia.
- GPU or `Float32` paths, automatic backend selection, or changing defaults.
- Running Julia and Taichi in one process, or promising a speedup.

## Decisions

### In-process Julia through juliacall

Use `juliacall` (PythonCall.jl) in a separate `.venv-julia` (Python 3.14,
`dearcygui==0.1.8`, NumPy, and `juliacall`). Windows wheels for these packages
and a Python/Julia NumPy round trip have been verified with this interpreter.
A pinned project at `julia/DcgRenderPipeline` (`Project.toml` + `Manifest.toml`)
contains a single `render_frame!` entry point. The adapter sets
`PYTHON_JULIACALL_THREADS` and `PYTHON_JULIACALL_PROJECT` before importing
`juliacall`, because Julia's thread count is fixed at startup. For
multithreaded JuliaCall, set `PYTHON_JULIACALL_HANDLE_SIGNALS=yes` before
importing it; this avoids JuliaCall's signal-handler warning, but changes
Python signal handling (including Ctrl-C behavior).

The installed Julia 1.13.4 passed NumPy round-trip smoke tests with 1 and 8
threads, including work observed on all 8 Julia threads. However, juliacall
0.9.37 reports a supported Julia range of 1.10.3–1.11, so 1.13.4 is outside its
declared compatibility range. Treat the smoke test as evidence that the bridge
works for this workload, not as proof of general compatibility. Before
performance comparisons, use a Julia version in juliacall's supported range or
explicitly validate and report the unsupported version. Record the Julia
version and compatibility warning with benchmark results.

Alternatives: a subprocess/socket server would add serialization each
frame. PyJulia is unmaintained. Separate environments avoid LLVM/runtime
conflicts between Taichi and Julia. Benchmarks run each backend in its own
process.

### Single packing boundary, command-buffer return

Python collects `WorldRenderPacket`s as it does today. A packer converts them to
structure-of-arrays buffers: packet kind and flags, vertex offsets/counts,
`Float64` world vertices, material/style ids, edge class descriptors, sort keys,
and camera and viewport parameters. NumPy arrays pass to Julia without
copying.

Python projects images, streams, text, and billboards with the existing code.
These projected entries go in an additional buffer, so Julia can still order
them. Julia returns flat arrays: ordered entry indices, clipped screen vertices
and offsets, visible line segments, styled edge segments with owners, cycle
flag, and stage counters/timings. Python maps entry indices back to their
materials and DCG emitters, and calls `emit_entries` code unchanged.

Rejected: calling Julia per stage or per object. That would repeat the Taichi
crossing overhead this experiment measures.

### Stage ports and parallelism

| Stage | Julia approach | Parallelism |
| --- | --- | --- |
| Projection/clipping (polygons, lines, face edges) | Port camera transform, back-face test, near-plane clip before divide, viewport clip/cleanup | `Threads.@threads` over packets, with two passes: count, then prefix-sum offsets, then fill |
| Broad phase | Same sorted X sweep, inclusive bounds, tie-breaking, pair order, coplanar edge filter | Parallel bounds; serial sweep or chunked sweep merged in Python's order |
| Exact tests | Port convex overlap and ray-plane depth with the same epsilons | Per-pair `@threads` into preallocated outcome arrays |
| Topological ordering | Same graph, stable tie-break, and cycle handling | Serial (determinism) |
| Styled-edge ownership | Same "later visible face owns" rule | Serial or per-edge after order is known |
| Line occlusion | Same per-line clipping against preceding polygons | Per-line `@threads`, then concatenate in line order |

Use fixed-size `SVector`/tuples and preallocated per-thread scratch. Do not
allocate per object on hot paths. Reuse buffers across rebuilds and grow them
only when needed. Output order never depends on thread scheduling.

### Parity contract

Python is the reference. Discrete outputs must match exactly: entry order,
rejections, clip topology, candidate pairs, directed edges, cycle flag, segment
counts, and edge owners. Numeric outputs must match with absolute `1e-9` and
relative `1e-10` tolerances, as in the Taichi experiments. Differential tests run
both pipelines on synthetic fixtures and real worlds: throne room, organic
frozen temple, town, and complex cave.

### Launcher, fallback, and telemetry

`town_hot_reload_profiling.parse_args` adds `--julia-pipeline` and
`--julia-threads N` (default 1, must be positive, and requires
`--julia-pipeline`). It rejects combinations with any `--taichi-*` option. The
backend is created once per process and survives rebuilds and world reloads.

If Julia is not found, startup fails with setup instructions. If a Julia error
occurs during a frame, the adapter disables the backend, warns, and renders that
frame and all later frames with the Python path. Python packing errors
propagate. Telemetry adds `julia_pack`, `julia_pipeline` (with per-stage
sub-timings reported by Julia), and `julia_unpack`. It also records thread
count, first-call (JIT) latency, and fallback state. Existing stage names stay
valid for the Python path.

### Benchmark

`Animation/ported_demos/benchmark_julia_pipeline.py` runs headless in the
current environment. For each configured mode (Python; Julia 1 or N threads), it
renders fixed camera views of the selected worlds and exports JSON to
`profiling-output/julia/`. These are raw samples, median, and P95 of stage and
full-rebuild times, plus workload counts, parity results, cold first-call time,
interpreter, revision, and thread count. Taichi numbers come from the existing
benchmarks in `.venv-taichi`, using the same views. A comparison script merges
the reports.

## Risks / Trade-offs

- **JIT latency**: First calls can take seconds. Report cold timing separately,
  and optionally warm up with a precompile workload. PackageCompiler sysimages
  are out of scope.
- **Port divergence**: The Python renderer is the reference. Port function by
  function with differential tests. Keep Julia boundary checks textually close
  to Python.
- **Packing cost**: Collection and packing remain Python costs and may dominate.
  Measure them separately. Cache packed static geometry by scene generation if
  the profile justifies it.
- **Line occlusion and ordering memory**: Use counted, two-pass output instead of
  fixed caps. Do not truncate output.
- **Toolchain availability**: Julia 1.13.4 and the Python 3.14 Julia venv are
  installed and smoke-tested on the current machine. Document juliaup/portable
  setup for other machines. Tests skip when Julia is missing.
- **JuliaCall compatibility**: The installed Julia 1.13.4 is outside
  juliacall 0.9.37's declared 1.10.3–1.11 range. The bridge smoke test passes,
  but renderer parity and benchmark evidence must record this limitation or be
  collected with a supported Julia version.
- **JuliaCall signal handling**: JuliaCall warns that multithreading is
  experimental and recommends `PYTHON_JULIACALL_HANDLE_SIGNALS=yes` to avoid
  signal-handler crashes; enabling it means Python Ctrl-C will not raise
  `KeyboardInterrupt`. Make this startup behavior explicit and test it.
- **GIL and threads**: Julia worker threads must not call Python. Only the
  calling thread touches Python objects.

## Migration Plan

Opt-in only. Omitting `--julia-pipeline` keeps today's behavior in both venvs.
Removing the experiment means deleting the Julia package, adapter, options, and
tests. No world or scene data changes.
