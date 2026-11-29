# Proposal

## Why

Interactive temple profiling shows that projection/clipping and broad-phase
candidate generation can consume a substantial share of rebuild time after
the exact tests are accelerated. Both stages contain numeric work that could
benefit from Taichi compilation and, where appropriate, parallel execution,
but their benefit and correctness must be measured on real scenes.

## What Changes

- Add independently selectable, opt-in Taichi CPU acceleration for polygon
  projection/clipping and sweep-and-prune broad-phase candidate generation.
- Preserve the Python default and existing exact-test options, including
  combinations with single-thread and multithread Taichi CPU modes.
- Preserve unsupported geometry and failure behavior with explicit Python
  fallback and observable backend coverage.
- Compare Python, one-thread Taichi, and eight-thread Taichi using identical
  scene and camera inputs, including cold-start, warm stage, and full-rebuild
  timings and correctness checks.
- Document launcher options, performance findings, limitations, and rollback.

## Capabilities

### New Capabilities

- `taichi-projection-clipping`: Optional CPU acceleration of projection and
  clipping while preserving projected output and unsupported primitive behavior.
- `taichi-broad-phase`: Optional CPU acceleration of sweep-and-prune candidate
  generation while preserving the renderer's sorting outcomes.

### Modified Capabilities

None.

## Impact

- Affects the shared renderer and sorter, the profiling host, the optional
  Taichi runtime and evaluator, tests, and profiling documentation.
- Reuses optional Taichi and NumPy dependencies; ordinary Python launches
  must not require them.
- Builds on the in-flight `add-taichi-renderer-exact-tests` change and its
  existing launch-owned runtime, without changing its default behavior.
