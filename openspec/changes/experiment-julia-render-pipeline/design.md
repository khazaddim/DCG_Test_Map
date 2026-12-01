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
contains a single `render_frame!` entry point. Before importing `juliacall`, the adapter sets `PYTHON_JULIACALL_THREADS`
(Julia's thread count is fixed at startup), `PYTHON_JULIAPKG_EXE` (so juliapkg
uses the chosen Julia instead of downloading its own), and puts the repository
root on `sys.path` so juliapkg discovers `julia/juliapkg.json`, which
dev-installs the package. This replaces the first draft's
`PYTHON_JULIACALL_PROJECT`. The ordering matters: `import juliacall` starts
Julia immediately, so anything that imports it earlier (a test module's
`importorskip`, for example) lets juliapkg pick and, if needed, download its
own Julia. That flips juliapkg's recorded executable and makes the next real
run re-resolve its packages over the network (7–14 s instead of about 2.4 s).
The tests therefore probe for juliacall with `importlib.util.find_spec`. For
multithreaded JuliaCall, set `PYTHON_JULIACALL_HANDLE_SIGNALS=yes` before
importing it; this avoids JuliaCall's signal-handler warning, but changes
Python signal handling (including Ctrl-C behavior). The adapter does this
only when more than one Julia thread is requested, and the launcher says so.

Julia version range. juliapkg requires Julia 1.10.3–1.11 here. The lower bound
is juliacall's `^1.10.3`; the upper bound comes from `OpenSSL_jll "<=python"`,
which caps Julia at 1.11 because this Python's OpenSSL is 3.0 and Julia 1.12+
ships OpenSSL_jll 3.5. The warning `Ignoring incompatible compat entry
OpenSSL_jll = ~3.0` on Julia 1.13.4 is the same mismatch. The pipeline does no
networking, so it is not expected to matter, but juliacall does not support
that combination. Evidence was therefore collected on both versions: the
installed Julia 1.13.4 and juliapkg's own Julia 1.11.9 (in range) pass the
same parity tests and benchmark parity, and their speedups are broadly
similar. juliapkg only warns about an out-of-range Julia while it
re-resolves, so a warm start says nothing; `julia_compatibility_warning`
reads the range from juliapkg and the launcher prints the Julia version, the
thread count, the startup time, and a warning when the version is outside the
range.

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
Images and billboards (polygons) and text (other entries) are packed as
pre-projected packet kinds 3 and 4, so Julia can still order them; streams are
never entries and stay in Python. Julia returns flat arrays: ordered entry indices, clipped screen vertices
and offsets, visible line segments, styled edge segments with owners, cycle
flag, and stage counters/timings. Python maps entry indices back to their
materials and DCG emitters, and calls `emit_entries` code unchanged.

Rejected: calling Julia per stage or per object. That would repeat the Taichi
crossing overhead this experiment measures.

### Stage ports and parallelism

| Stage | Julia approach | Parallelism |
| --- | --- | --- |
| Projection/clipping (polygons, lines, face edges) | Port camera transform, back-face test, near-plane clip before divide, viewport clip/cleanup | `Threads.@threads` over fixed chunks of packets; each chunk fills its own growable buffers, then the chunks are copied into flat arrays in chunk order |
| Broad phase | Same sorted X sweep, inclusive bounds, tie-breaking, pair order, coplanar edge filter | Parallel per-packet bounds and planes in chunks; the sweep itself is serial so the pair order is Python's |
| Exact tests | Port convex overlap and ray-plane depth with the same epsilons | Per-chunk `@threads` over candidate pairs into preallocated outcome arrays |
| Topological ordering | Same graph, stable tie-break, and cycle handling | Serial (determinism) |
| Styled-edge ownership | Same "later visible face owns" rule | Serial after order is known |
| Line occlusion | Same per-line clipping against preceding polygons | Per-chunk `@threads` over lines, then chunk outputs concatenated in line order |

Chunk count is `min(n, 4 × threads)` over a static contiguous partition, so
output never depends on scheduling. The first draft's count / prefix-sum / fill
passes were replaced by this per-chunk buffer merge, which needs no counting
pass and still gives identical output at any thread count.

Use fixed-size `SVector`/tuples and preallocated per-thread scratch. Do not
allocate per object on hot paths. Reuse buffers across rebuilds and grow them
only when needed. Output order never depends on thread scheduling.

### Parity contract

Python is the reference. Discrete outputs must match exactly: entry order,
rejections, clip topology, candidate pairs, directed edges, cycle flag, segment
counts, and edge owners. Numeric outputs are allowed absolute `1e-9` and
relative `1e-10` tolerances, as in the Taichi experiments, but the port
achieves more: every compared value is bit-identical. That needed two
choices. Julia keeps Python's operation order with no fused multiply-add, and
it mirrors CPython 3.12+'s compensated (Neumaier) `sum()` (`pysum_*`), because
the reference uses `sum()` for centroids, areas, and average depths. Python
also supplies the trig values (`frame_vector`) so Julia never recomputes them.
Differential tests run both pipelines on synthetic fixtures, seeded fuzz
polygons, and real worlds: throne room, organic frozen temple, town, and complex
cave.

Entries carry only the edge segments they own, so the backend, not the entries,
reports `styled_edge_segments` and `styled_edge_lines`.

### Launcher, fallback, and telemetry

`town_hot_reload_profiling.parse_args` adds `--julia-pipeline` and
`--julia-threads N` (default 1, must be positive, and requires
`--julia-pipeline`). It rejects combinations with any `--taichi-*` option, and
with `--no-reuse-camera-transforms`, which has no effect. The
backend is created once per process, survives rebuilds and world reloads, and
is imported lazily so default launches never import `juliacall`.

If Julia is not found, startup exits with a one-line message and setup
instructions. If any exception occurs inside the backend (packing, the Julia
call, or unpacking), the renderer records `pipeline_fallback_reason`, drops the
backend permanently, and renders that frame and all later frames with the Python
path. A backend that returns `None` for a frame (for example an unsupported
sorter configuration) falls back for that frame only and stays attached.
`StageBackendStats` carries the Julia counters (`backend="julia"`, Julia and
Python packet counts, `packing_ns`, `kernel_ns`, `reconstruction_ns`,
`initialization_ns`, `first_use_ns`, and the thread count in `diagnostic`), and
after a fallback it carries "Julia pipeline disabled, using Python: reason".
These reach telemetry exports through `projection_stats`, and the profiling
panel shows a Julia block instead of the Taichi lines. Julia reports
broad-phase, exact-test, ordering, and occlusion time; the renderer moves it out
of `projection_clipping` into those stages (`StageMeasurements.reassign`), so
stage names stay valid across backends. Packing, unpacking, and Julia
projection remain in `projection_clipping`.

### Thread ownership

A Julia backend must be called from the thread that constructed it. Measured
with juliacall 0.9.37 on Julia 1.13.4: with 1 Julia thread, a call from another
Python thread deadlocks inside PythonCall (the `@threads` tasks never run);
with 4 Julia threads the same calls worked and matched the reference. A hang is
worse than an error, so `JuliaRenderPipeline.run` raises `JuliaThreadError` from
any other thread and the renderer takes the normal permanent fallback with the
reason visible. Today's host renders only from its main loop, so this never
triggers; it protects future code, such as DearCyGui callback threads. A
dedicated Julia executor thread was considered and rejected for this
experiment because it complicates juliacall's exit handling. The backend's
workspace is also shared, so concurrent calls are unsafe even where they happen
to work.

### Benchmark

`Animation/ported_demos/benchmark_julia_pipeline.py` runs headless in
`.venv-julia`. One invocation measures one Julia thread count (Julia fixes it
per process) plus its own Python baseline, on fixed camera views of the
selected worlds, and writes JSON to a new `--output` file (reports live under
the gitignored `profiling-output/`). Before timing, every workload is compared
against the Python reference and the run aborts on any parity failure or
backend fallback. The report has raw samples, the median of stage and
full-rebuild times, the pack / Julia / unpack split, workload counts, Julia
initialization and first-call (JIT) time, the Julia version, and the thread
count. P95 is computed by the merger from the raw samples (nearest rank, which
is the maximum at 10 samples). The Taichi numbers come from `benchmark_taichi_stages.py` in
`.venv-taichi`, extended additively so the same four worlds and fixed view are
available; its report has no package versions or first-call time. `merge_pipeline_reports.py` merges the reports and reports each
backend's speedup against that report's own Python baseline, because the two
venvs run different Python versions (3.11 and 3.14) and raw times are not
directly comparable.

## Risks / Trade-offs

- **JIT latency**: First calls can take seconds. Report cold timing separately,
  and optionally warm up with a precompile workload. PackageCompiler sysimages
  are out of scope.
- **Port divergence**: The Python renderer is the reference. Port function by
  function with differential tests. Keep Julia boundary checks textually close
  to Python.
- **Packing cost**: Collection and packing remain Python costs and dominate.
  Measured on Julia 1.13.4 at one thread, the Julia call is 2–8 % of the
  full rebuild on eight of nine workloads (42 % on dense-128), while
  collection, packing, unpacking and node creation together are 74–96 %
  (51 % on dense-128). Unpacking alone is 21–23 ms on the temple at zoom 0.25
  and on volcano-cave. Consequently eight threads barely change totals and are
  slower on tiny frames. Caching packed static geometry by scene generation
  and lazy entry materialization are the next candidates; neither is done here.
- **Line occlusion and ordering memory**: Chunk outputs are growable per-chunk
  buffers merged in order. Nothing is truncated, and no fixed caps exist.
- **Toolchain availability**: Julia 1.13.4 and the Python 3.14 Julia venv are
  installed and tested on the current machine. Document juliaup/portable
  setup for other machines. Tests skip when Julia is missing.
- **JuliaCall compatibility**: Julia 1.13.4 is outside the 1.10.3–1.11 range
  juliapkg requires (see above). Parity and benchmarks were collected on 1.13.4
  and on in-range Julia 1.11.9, with matching results.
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
