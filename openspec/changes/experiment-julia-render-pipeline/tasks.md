# Tasks

## 1. Environment

- [x] 1.1 Install Julia and verify its version. Julia 1.13.4 is installed system-wide. It is outside the Julia 1.10.3–1.11 range juliapkg requires for this Python (juliacall's `^1.10.3` lower bound, and an upper bound from `OpenSSL_jll "<=python"` because Python's OpenSSL is 3.0); juliapkg also downloaded Julia 1.11.9 into `.venv-julia`.
- [x] 1.2 Create `.venv-julia` with Python 3.14, `dearcygui==0.1.8`, NumPy, and `juliacall`; verify Python/Julia NumPy array round trips with 1 and 8 Julia threads. The 8-thread smoke test observed work on all 8 threads.
- [x] 1.3 Scaffold `julia/DcgRenderPipeline` with a pinned `Project.toml`/`Manifest.toml`; repeat the bridge and thread-count checks using that pinned project, and run them with a Julia version in juliacall's declared compatibility range. Scaffold, manifest and checks pass on Julia 1.13.4, and the same 59 parity tests (including the 1- and 8-thread identity check) and the full benchmark pass on Julia 1.11.9, which is inside the range.

## 2. Packing boundary and adapter

- [x] 2.1 Implement a Python packer from `WorldRenderPacket`s and the frame to structure-of-arrays buffers, plus a Python reference unpacker; verify round-trip tests on mixed-primitive fixtures.
- [x] 2.2 Add a full-pipeline backend hook in `CpuRenderer3D` and `julia_pipeline_backend.py`, which maps the returned command buffer to `emit_entries`; verify the Python path is unchanged when no backend is configured.

## 3. Julia stage ports (each with differential tests against Python)

- [x] 3.1 Port projection, clipping, and face-edge projection with parallel chunked output merged in chunk order; verify the visible, rejected, near-plane, viewport-edge, and degenerate cases.
- [x] 3.2 Port the broad-phase sweep and coplanar filter with Python's pair order; verify sparse, dense, touching-boundary, and degenerate inputs.
- [x] 3.3 Port the parallel exact overlap/depth tests; verify per-pair depths and directed edges within tolerance.
- [x] 3.4 Port topological ordering, tie-breaks, and cycle handling, including ordering pre-projected Python entries; verify order and cycle flags exactly.
- [x] 3.5 Port styled-edge ownership and parallel line occlusion; verify owners, segment counts, and segment endpoints.
- [x] 3.6 Verify that 1-thread and 8-thread outputs are identical on all fixtures and on real worlds: throne room, organic frozen temple, town, and complex cave.

## 4. Launcher, fallback, and telemetry

- [x] 4.1 Add `--julia-pipeline`/`--julia-threads` to the shared profiling parser with Taichi conflict checks; verify valid and invalid combinations, `--help`, and that default launches do not import `juliacall`.
- [x] 4.2 Implement missing-Julia startup errors and runtime-error fallback to Python; verify both paths with tests. Julia is also refused from any thread other than the one that created it, because a foreign-thread call deadlocks at 1 Julia thread; the renderer then falls back with the reason shown.
- [x] 4.3 Add Julia pack/pipeline/unpack timings, per-stage sub-timings, thread count, first-call latency, and fallback state to telemetry, the panel, and exports; verify an interactive throne room run.

## 5. Evidence

- [x] 5.1 Add `benchmark_julia_pipeline.py` and a report merger that includes the existing Taichi benchmark output; verify a smoke run.
- [x] 5.2 Run sequential comparisons (Python, Taichi 1/8, Julia 1/8) on fixed views of the four worlds; record the commands, environment, raw samples, stage and full-rebuild timings, cold JIT time, and parity in `JULIA_PIPELINE.md`. Nine workloads (the four worlds plus five synthetic and temple cases) were run for Taichi and for Julia 1.13.4 and 1.11.9 at 1 and 8 threads; raw samples are in the gitignored `profiling-output` reports.
- [x] 5.3 Document setup and launcher commands in `README.md`/`JULIA_PIPELINE.md` and summarize findings without claiming FPS from headless runs; run the focused regression tests for renderer, sorter, profiling, and Taichi. Final runs: the full suite in `.venv-julia` gave 563 passed, 12 skipped and 3 failed; the Taichi-gated tests in `.venv-taichi` gave 187 passed, 1 skipped and 2 failed. All 3 failures are pre-existing and identical at HEAD.
