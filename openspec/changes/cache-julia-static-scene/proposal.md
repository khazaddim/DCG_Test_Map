# Proposal

## Why

The Julia renderer substantially reduces numeric-stage time, but repeated scene
collection, input packing, and output reconstruction remain significant.
Most demo world geometry is unchanged during camera and avatar movement.

## What Changes

- Add an opt-in experiment that retains eligible static world data across Julia
  render rebuilds while updating dynamic geometry and camera inputs.
- Preserve existing rendering behavior, including uncached camera-dependent
  primitives and safe invalidation when the world changes or reloads.
- Measure correctness and end-to-end performance against the existing Julia
  pipeline for representative demo scenes and camera and avatar movement.

## Capabilities

### New Capabilities

- `julia-static-scene-cache`: Optional reuse of static scene data by the Julia
  renderer, with correctness-preserving updates and invalidation.

### Modified Capabilities

None.

## Impact

- Julia pipeline adapter, renderer collection and demo launch configuration.
- Scene/world lifecycle and hot-reload integration where required for safe
  cache ownership and invalidation.
- Julia parity tests, benchmarks, and experiment documentation; no new
  dependency is anticipated.
