# Tasks

## 1. Environment

- [x] 1.1 Install Julia and verify its version. Julia 1.13.4 is installed; note that it is outside juliacall 0.9.37's declared Julia 1.10.3–1.11 compatibility range.
- [x] 1.2 Create `.venv-julia` with Python 3.14, `dearcygui==0.1.8`, NumPy, and `juliacall`; verify Python/Julia NumPy array round trips with 1 and 8 Julia threads. The 8-thread smoke test observed work on all 8 threads.
- [ ] 1.3 Scaffold `julia/DcgRenderPipeline` with a pinned `Project.toml`/`Manifest.toml`; repeat the bridge and thread-count checks using that pinned project, and run them with a Julia version in juliacall's declared compatibility range.

## 2. Packing boundary and adapter

- [ ] 2.1 Implement a Python packer from `WorldRenderPacket`s and the frame to structure-of-arrays buffers, plus a Python reference unpacker; verify round-trip tests on mixed-primitive fixtures.
- [ ] 2.2 Add a full-pipeline backend hook in `CpuRenderer3D` and `julia_pipeline_backend.py`, which maps the returned command buffer to `emit_entries`; verify the Python path is unchanged when no backend is configured.

## 3. Julia stage ports (each with differential tests against Python)

- [ ] 3.1 Port projection, clipping, and face-edge projection with parallel, two-pass, counted output; verify the visible, rejected, near-plane, viewport-edge, and degenerate cases.
- [ ] 3.2 Port the broad-phase sweep and coplanar filter with Python's pair order; verify sparse, dense, touching-boundary, and degenerate inputs.
- [ ] 3.3 Port the parallel exact overlap/depth tests; verify per-pair depths and directed edges within tolerance.
- [ ] 3.4 Port topological ordering, tie-breaks, and cycle handling, including ordering pre-projected Python entries; verify order and cycle flags exactly.
- [ ] 3.5 Port styled-edge ownership and parallel line occlusion; verify owners, segment counts, and segment endpoints.
- [ ] 3.6 Verify that 1-thread and 8-thread outputs are identical on all fixtures and on real worlds: throne room, organic frozen temple, town, and complex cave.

## 4. Launcher, fallback, and telemetry

- [ ] 4.1 Add `--julia-pipeline`/`--julia-threads` to the shared profiling parser with Taichi conflict checks; verify valid and invalid combinations, `--help`, and that default launches do not import `juliacall`.
- [ ] 4.2 Implement missing-Julia startup errors and runtime-error fallback to Python; verify both paths with tests.
- [ ] 4.3 Add Julia pack/pipeline/unpack timings, per-stage sub-timings, thread count, first-call latency, and fallback state to telemetry, the panel, and exports; verify an interactive throne room run.

## 5. Evidence

- [ ] 5.1 Add `benchmark_julia_pipeline.py` and a report merger that includes the existing Taichi benchmark output; verify a smoke run.
- [ ] 5.2 Run sequential comparisons (Python, Taichi 1/8, Julia 1/8) on fixed views of the four worlds; record the commands, environment, raw samples, stage and full-rebuild timings, cold JIT time, and parity in `JULIA_PIPELINE.md`.
- [ ] 5.3 Document setup and launcher commands in `README.md`/`JULIA_PIPELINE.md` and summarize findings without claiming FPS from headless runs; run the focused regression tests for renderer, sorter, profiling, and Taichi.
