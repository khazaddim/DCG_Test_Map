## ADDED Requirements

### Requirement: Opt-in Julia pipeline selection

Profiling launchers SHALL provide `--julia-pipeline` and `--julia-threads N` startup options. Without these options, launchers SHALL behave as before. `--julia-threads` SHALL require `--julia-pipeline` and a positive integer. Combining either Julia option with any `--taichi-*` option SHALL be a startup error.

When Julia is selected, startup SHALL report the detected Julia version and warn if it is outside the installed juliacall version's declared compatibility range. Multithreaded startup SHALL configure JuliaCall's signal handling before importing juliacall and SHALL make the resulting Python signal-handling tradeoff clear.

#### Scenario: Default launch unchanged
- **WHEN** a launcher starts without Julia options
- **THEN** the renderer uses the existing Python or Taichi path and does not import `juliacall`

#### Scenario: Invalid combinations
- **WHEN** `--julia-threads` is given without `--julia-pipeline`, with a value below 1, or with any `--taichi-*` option
- **THEN** argument parsing fails with a clear message

#### Scenario: Julia unavailable
- **WHEN** `--julia-pipeline` is given but Julia or `juliacall` cannot be loaded
- **THEN** startup fails with setup instructions instead of silently using Python

#### Scenario: Julia version outside juliacall compatibility range
- **WHEN** `--julia-pipeline` is given and the installed Julia version is outside juliacall's declared compatibility range
- **THEN** startup reports the detected version and compatibility warning, and benchmark output records the version

#### Scenario: Multithreaded JuliaCall signal handling
- **WHEN** the Julia backend starts with more than one thread
- **THEN** JuliaCall signal handling is configured before import and the Python Ctrl-C tradeoff is documented

### Requirement: Single-crossing numeric pipeline

With the Julia pipeline selected, each rebuild SHALL pack the collected packets in Python and make one Julia call. That call SHALL perform projection and clipping, face-edge projection, broad phase, exact tests, topological ordering, styled-edge ownership, and line-occlusion preparation. It SHALL return a command buffer. Scene collection and DearCyGui node creation SHALL remain in Python. Julia worker threads SHALL NOT access Python objects.

#### Scenario: Mixed primitive scene
- **WHEN** a scene contains polygons, lines, styled mesh edges, images, streams, text, and billboards
- **THEN** non-numeric primitives are projected in Python, included in Julia ordering as pre-projected entries, and emitted in the order Julia returns

#### Scenario: Reload and rebuild
- **WHEN** the world reloads or rebuilds repeatedly
- **THEN** the same Julia runtime and thread count are reused without reinitializing

### Requirement: Deterministic parity with the Python renderer

For identical packets, camera, and viewport, the Julia pipeline SHALL produce the same entry order, rejections, clip topology, candidate pairs, directed edges, cycle flag, styled-edge owners, and visible-segment counts as the Python renderer. Numeric values SHALL agree within absolute tolerance `1e-9` and relative tolerance `1e-10`. Results SHALL NOT vary with thread count.

#### Scenario: Thread-count independence
- **WHEN** the same frame is rendered with 1 thread and 8 threads
- **THEN** the discrete outputs are identical

#### Scenario: Boundary fixtures
- **WHEN** inputs exercise near-plane and viewport edges, touching bounds, depth ties, degenerate polygons, coplanar edges, or a real ordering cycle
- **THEN** the Julia outputs match the Python reference

### Requirement: Runtime failure fallback

If a Julia error occurs during a rebuild, the adapter SHALL discard partial Julia output, warn once, disable the Julia backend for the session, and render with the Python pipeline. Telemetry SHALL record the fallback.

#### Scenario: Julia exception mid-session
- **WHEN** the Julia call raises an error
- **THEN** the frame is rendered with Python, and later frames use Python and report the disabled backend

### Requirement: Comparative profiling

Telemetry and exports SHALL report the Julia backend and thread count, pack, Julia-stage, and unpack timings, first-call latency separately from warm timings, and fallback state. A headless benchmark SHALL compare Python, Julia with 1 thread, and Julia with N threads on fixed world views. It SHALL include parity results, workload counts, raw samples, median, and P95, and it SHALL write reports under `profiling-output/`. The reports SHALL be mergeable with matching Taichi benchmark reports.

#### Scenario: Benchmark run
- **WHEN** the benchmark runs on the configured worlds and views
- **THEN** each mode's report includes full-rebuild and per-stage timings with packing and node creation, cold and warm results, workload counts, parity status, and environment details
