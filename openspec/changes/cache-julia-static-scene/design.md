# Design

## Context

The renderer collects scene packets before invoking the Julia backend.
`FramePacker` rebuilds numeric arrays from those packets on every rebuild;
Julia receives NumPy buffers through JuliaCall and reuses a workspace for
frame-specific output. See the proposal and `JULIA_DATA_TRANSFER_OPTIMIZATION.md`.

## Goals / Non-Goals

**Goals:**

- Avoid repeated collection and packing of explicitly safe static geometry.
- Retain correct dynamic objects, camera-dependent behavior, and hot reload.
- Measure actual end-to-end impact rather than assuming a speedup.

**Non-Goals:**

- Cache projected geometry, sorting, or occlusion across camera changes.
- Redesign output reconstruction or the DearCyGui emitter in this experiment.
- Infer immutability for arbitrary user-provided renderables.

## Decisions

### Explicit opt-in and conservative eligibility

The experiment is opt-in; the existing renderer remains the baseline. Cache
only explicitly supported built-in object types whose collection is safe
across frames and whose state can be checked automatically. Recheck that state
on each rebuild, and recollect changed objects. Continue collecting
frame-dependent renderables such as billboards on each rebuild. Use the
existing path for objects or nested values that cannot be checked safely.

Alternative: automatically cache all objects other than the avatar. This risks
stale data because scene objects and materials can change and collection can
depend on the frame.

### Retain source geometry, not camera results

Retain eligible packets and their packed numeric data with stable ordering and
metadata. Supply current camera inputs and dynamic objects on each rebuild;
recompute projection, sorting, and occlusion in Julia. Retained NumPy buffers
can already be shared with Julia, so persistent Julia-owned copies are not
required unless measurement demonstrates a benefit.

Alternative: reuse projected output. Camera movement invalidates projection
and ordering, making this unsafe for the requested interaction.

### Explicit invalidation and ownership

Tie cached data to its scene and detect direct object changes without requiring
callers to explicitly invalidate it. Mutations to eligible static objects,
membership, visibility, and materials must invalidate affected entries or
cause the object to bypass caching. Replace the cache on successful scene
replacement, and retain the old cache on failed reload. Preserve packet
order, edge ownership, texture lifetimes, and existing world locking.

Alternative: rely only on scene identity or reload generation. Neither detects
in-place mutation and would silently render stale data.

### Compare like-for-like

Use the existing parity machinery and report separate collection, packing,
Julia numeric work, reconstruction, and full rebuild timings. Compare cache
enabled and disabled on the same machine and scene, including camera and
avatar changes. Run measurements sequentially and distinguish headless rebuild
timings from interactive frame rate.

## Risks / Trade-offs

- Stale cached data from in-place mutation -> automatic state checks; values
  that cannot be safely checked stay dynamic.
- Merging static and dynamic data may erase the savings -> measure full rebuilds
  and avoid claiming improvement without comparable evidence.
- Preserving Python metadata and shared buffers extends resource lifetimes ->
  release old cache only after a successful world swap, and test ownership.
- Unpacking and node creation remain -> input caching cannot remove all latency.

## Migration Plan

Default behavior stays unchanged. Enable the experimental option for trials;
disable it to return to the existing Julia path.
