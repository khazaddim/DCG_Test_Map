# Tasks

## 1. Shared runtime and launch configuration

- [ ] 1.1 Refactor Taichi runtime ownership to initialize once for any selected CPU stages; verify exact-only, Vulkan-only, and no-option launches retain their current behavior and no-option runs do not import Taichi.
- [ ] 1.2 Add independent profiling-launcher selection for projection and broad phase, permit the existing CPU thread option for any selected CPU stage, and reject CPU-stage plus Vulkan combinations; verify valid and invalid CLI combinations with focused tests and `--help`.
- [ ] 1.3 Verify a shared CPU runtime and selected thread count survive repeated rebuilds and world reloads, and that failures are surfaced without changing unrelated backend behavior.

## 2. Taichi projection and clipping

- [ ] 2.1 Implement bounded float64 batching for supported solid polygons and ordered reconstruction, retaining camera points, clipping and material semantics; verify focused differential tests for visible, rejected, near-plane, viewport-edge, boundary and degenerate cases.
- [ ] 2.2 Route unsupported primitives and capacity overflow through Python, and discard/recompute failed batches; verify mixed image, line, text, billboard and stream inputs, counts, metadata, ordering and diagnostic behavior.
- [ ] 2.3 Add per-stage projection backend, accelerated/Python/fallback counts, initialization and first-use diagnostics to profiling and exports; verify empty, Python, Taichi, mixed and failure cases.
- [ ] 2.4 Document the projection option, supported geometry and fallback; verify the documented launcher command and profiler indicators.

## 3. Taichi broad phase

- [ ] 3.1 Implement bounded accelerated sweep-and-prune candidate generation with deterministic ordering and counters; verify equality with Python for sparse, dense, touching-boundary and degenerate inputs, including capacity fallback.
- [ ] 3.2 Integrate broad-phase selection without changing all-pairs, coplanar filtering or exact-stage selection; verify pair order, filtering, directed edges, stable output order and cycles against Python.
- [ ] 3.3 Add broad-phase backend and fallback diagnostics to profiling and exports; verify successful, empty, unsupported and failed batches identify actual work without partial results.
- [ ] 3.4 Document the broad-phase option and bounded fallback; verify the documented launcher command and profiler indicators.

## 4. Comparative evidence and integration

- [ ] 4.1 Add repeatable headless comparisons for baseline, one-thread and eight-thread CPU modes, with each stage isolated and then combined with the exact backend; verify reports include workload counts, parity, packing/reconstruction, cold and warm timings.
- [ ] 4.2 Run sequential comparisons on fixed default and wide Organic Frozen Temple views and representative sparse, dense and clipping fixtures; record commands, environment, raw samples, stage timings, fallback counts and correctness in a report.
- [ ] 4.3 Compare complete rebuild timings on matching workloads and smoke-test interactive temple rendering and reload for independent and combined modes; record results and any display limitation without claiming FPS from headless measurements.
- [ ] 4.4 Run focused renderer, sorter, profiling and reload regression tests, verify unaffected defaults and Vulkan-only behavior, and document observed performance and any limitations without promising speedup.
