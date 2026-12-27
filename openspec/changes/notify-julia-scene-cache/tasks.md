# Tasks

## 1. Scene change tracking

- [x] 1.1 Add scene membership and supported-object change tracking, including direct assignments, visibility, shared ownership, and independent consumers; verify each behavior with focused tests.
- [x] 1.2 Handle supported nested mutable state and conservatively fall back for untrackable values and custom renderables; test in-place changes, replacement, removal, and cleanup.
- [x] 1.3 Document the change-tracking contract and safe fallback behavior; verify existing scene mutation and default rendering tests.

## 2. Julia cache integration

- [x] 2.1 Update static packet reuse to use notifications without inspecting unchanged tracked world objects each rebuild; test cache hits, dirty updates, dynamic avatar, and packet ordering.
- [x] 2.2 Update packed-buffer reuse to avoid full static packet identity checks and safely handle dynamic layout changes and renderer options; verify focused packing and parity tests.
- [x] 2.3 Verify cached versus uncached output for camera and avatar motion, nested changes, billboards, scene membership, and successful and failed world reloads; document cache behavior and launch options.

## 3. Demo performance comparison

- [x] 3.1 Run a smoke benchmark and then sequential matching uncached and cached Julia motion workloads for all available demo worlds; verify parity, report shape, and workload coverage.
- [x] 3.2 Investigate and repeat regressed or noisy cases, then report per-demo rebuild medians and percentage changes, stage timings, run conditions, and remaining regressions in the documentation and chat.
