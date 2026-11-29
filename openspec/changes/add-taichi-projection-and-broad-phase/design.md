# Design

## Context

`CpuRenderer3D` materializes world packets and projects them one at a time.
Polygon projection retains original camera-space vertices for later depth and
occlusion work, while near-plane and viewport clipping produce screen-space
vertices. `OverlapDepthSorter` then generates candidates with a sorted X
sweep and an active set before exact testing and topological ordering.

The existing exact-stage adapter owns an optional process-global Taichi runtime.
The profiling launchers already select CPU thread count or an experimental
Vulkan float32 exact path. See the proposal and capability specs for scope and
observable requirements.

## Goals / Non-Goals

**Goals:**

- Support independently selectable acceleration of both stages, and allow
  their CPU combination with the existing Taichi exact-test stage.
- Enable a fair comparison of Python, compiled single-thread CPU, and
  multithread CPU including setup, packing, and reconstruction overhead.
- Preserve the renderer's scene semantics, deterministic ordering, reload
  ownership, and Python fallback.

**Non-Goals:**

- Accelerating scene collection, line occlusion, graph ordering, DCG node
  creation, or GPU rendering.
- Adding a new Vulkan float32 projection or broad-phase path, automatically
  selecting a backend, or promising a speedup.
- Replacing all-pairs or the coplanar edge filter, changing clipping
  tolerances, or modifying world modules.

## Decisions

### Independent stage selection with one CPU runtime

Expose two explicit opt-in options through the shared profiling host, one per
new stage. Extend the existing CPU thread option so it works when any Taichi
CPU stage is selected, retaining one thread by default and accepting eight
for the comparison. The existing exact-only command and no-option path keep
their behavior. At launch, a single owner initializes Taichi CPU `float64`
with fast math disabled and supplies all selected stage adapters; reloads and
rebuilds reuse that runtime without resetting it. The framework remains
independent of Taichi imports when its backend is not configured.

Taichi is process-global, so reject simultaneous Vulkan exact and CPU-stage
selection with a clear startup error, rather than silently switching backends
or attempting multiple incompatible initializations. Existing Vulkan-only
behavior remains available. Do not initialize a separate runtime per stage.

### Batch solid polygon numeric projection

After collection, pack supported solid polygon inputs and camera parameters
into bounded numeric arrays; execute independent polygon work using `float64`.
Keep material resolution, back-face and object-specific behavior consistent
with Python, preserving original camera-space points as well as clipped
screen-space points and stable packet indices. Use the existing Python path
for unsupported packet types, image paths, or any polygon whose input/output
capacity is exceeded; merge results in original packet order. Clipping must
perform near-plane clipping before perspective division, then viewport
clipping and cleanup, with the same boundary decisions as Python.

Start with solid polygons instead of rewriting all primitive handling: lines,
text, streams, images and other unsupported cases retain their current path.
Capacity handling must be explicit, not truncation. Differential tests compare
topology, rejection and metadata exactly, numeric values to the spec's
double-precision tolerances, and downstream ordering exactly.

### Compile candidate generation without changing the sweep contract

Pack projected bounds and preserve the existing sorted sweep's tie-breaking,
inclusive boundary checks, pair sequence, and counters. Explore compiled
single-thread sweep and parallel bounds or overlap work rather than forcing a
fully parallel sweep. Use bounded chunks or a counted allocation strategy for
variable candidate output; if limits are exceeded, rerun the complete batch
in Python. Never substitute unbounded all-pairs materialization for the sweep.
Apply the existing optional coplanar filter to the same candidate sequence.
Candidate order is part of the compatibility contract because it influences
determinism downstream.

### Make failure and timing visible

As with the existing exact backend, unsupported work falls back explicitly;
recognized runtime or initialization failures disable the affected backend,
discard incomplete output, warn, and recompute the full affected batch in
Python. Unexpected application errors propagate. Keep stage timing boundaries
inclusive of packing, synchronization, reconstruction, and fallback.
Profiling and exports report actual stage backend, accelerated/Python counts,
fallback and diagnostic, initialization, and first use; distinguish skipped
or empty batches from successful accelerated work. Do not mutate DCG objects
from Taichi workers.

Compare CPU-only baseline, one-thread and eight-thread modes on identical
scenes and cameras, with each stage isolated and then combined with the
existing exact backend. Run benchmarks sequentially; record raw samples,
workload counts, parity, stage times and full-rebuild times, startup costs,
interpreter, revision, and environment. Headless measurements do not establish
interactive FPS; confirm the integration separately in a profiling window.
If performance is worse, retain an opt-in comparison rather than changing the
default or presenting a speedup as established.

## Risks / Trade-offs

- **Boundary sensitivity**: tiny numeric differences can change clipping or
  ordering; use float64, targeted boundary tests, parity on real scenes, and
  Python fallback for unsupported cases.
- **Packing and output costs**: compiled work may not amortize conversion or
  synchronization; measure end-to-end stages and total rebuilds.
- **Dense output and variable clipping**: pair or vertex counts can exceed
  buffers; use bounded work and explicit complete fallback.
- **Global runtime conflict**: multiple Taichi initializations can invalidate
  active backends; initialize once, reject CPU/Vulkan conflicts and test reload.
- **Scene evolution**: Python object types and DCG resources are diverse;
  preserve their existing processing and verify mixed scenes.

## Migration Plan

Ship both new stages disabled. Existing launches, including Taichi exact-only
and Vulkan exact-only, continue unchanged. Users can opt in per stage and
return to Python by omitting the new options. No world data migration is needed.
