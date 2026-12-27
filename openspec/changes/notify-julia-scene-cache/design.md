# Design

## Context

The existing experimental cache in the active `cache-julia-static-scene`
change checks supported object signatures on every collection and compares
static packet identities during packing. The scene exposes add, remove, and
update methods, but demo movement also assigns `Box3D.center` directly. Mesh
edge styles include mutable mappings. The viewport's dirty flag requests a
redraw; it does not identify which scene data changed.

## Goals / Non-Goals

**Goals:**

- Avoid a full static-object state scan on unchanged tracked scenes.
- Preserve existing direct-mutation behavior and support independent cache
  consumers without lost notifications.
- Measure all demo workloads without assuming every result will improve.

**Non-Goals:**

- Cache camera projection, ordering, or occlusion.
- Infer safe tracking for arbitrary custom renderables or nested mutable data.
- Guarantee a positive timing improvement for every demo or interactive FPS.

## Decisions

### Track source changes, not redraw requests

Give scenes monotonically increasing structure and object-change revisions,
with a way for consumers to identify changed objects since their last
observation. Supported built-in primitives notify each containing scene when
relevant fields change, including direct assignment. Track supported in-place
mutable mappings or conservatively use a dynamic/checking path where reliable
tracking is not possible. Support shared objects and independent consumers;
notifications must not be consumed globally by one cache. Make ownership and
subscription cleanup safe when objects or scenes are removed.

Do not rely only on `Scene3D.update_object`: existing code assigns object
fields directly. Do not rely on a boolean reset by the renderer: one consumer
could hide changes from another. Preserve existing scene mutation and render
invalidation behavior.

### Separate static, dynamic, and frame-dependent work

Build and retain ordered static scene data and update only dirty tracked
objects when possible. Keep the moving avatar, billboards, and unsupported
objects on an appropriate dynamic or safe checking path. Avoid replacing a
signature scan with an equally expensive full packet-identity scan in the
packer. Preserve packet order, visibility, metadata, renderer options, and
resource ownership. Rebuild the relevant layout when dynamic packet counts or
other compatibility assumptions change.

Retain world-space data, not projected output; camera changes still require
projection, sorting, clipping, and occlusion. NumPy buffers already passed to
Julia can be reused where safe; Julia-owned copies are not a prerequisite.

### Respect scene replacement and fallback boundaries

Cache ownership follows the scene. A successful hot reload publishes a
complete new world under the existing lock and replaces the cache as needed;
a failed candidate leaves the active world and its cache intact. Unknown
objects and unsafe nested values must not silently become static. Default
non-cache rendering remains available.

### Compare matching workloads

Use the existing headless Julia benchmark with the same demos, viewport,
motion, thread count, warmups, and samples for uncached and revised-cache
runs. Execute performance runs sequentially and separately from tests.
Check parity, raw samples, collection, packing, reconstruction, and total
rebuild timings. Repeat noisy or regressed cases and report actual results,
not a blanket claim of improvement.

## Risks / Trade-offs

- Missed mutation notifications can produce stale geometry -> focused tests
  for field assignment, visibility, nested mutation, sharing, and fallback.
- Notification bookkeeping or buffer layout changes can erase savings ->
  measure end-to-end and investigate regressions rather than assuming success.
- A mutable object can be shared or removed -> ensure every current owner is
  notified and stale subscriptions do not retain obsolete scenes.
- Frame-dependent objects and renderer options can invalidate assumptions ->
  refresh dynamic data and rebuild incompatible layouts.
- Timing noise and unsupported runtime combinations can distort conclusions ->
  document runtime, workload, samples, and repeat comparisons.

## Migration Plan

Keep the Julia cache opt-in and retain the uncached Julia path for comparison
and rollback. Existing callers can continue assigning supported fields directly.
