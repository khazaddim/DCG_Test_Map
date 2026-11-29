# Spec Delta

## Purpose

Provide optional accelerated polygon projection and clipping while preserving
the renderer's existing visible behavior and Python fallback.

## ADDED Requirements

### Requirement: Optional projection acceleration

The renderer SHALL offer opt-in Taichi CPU projection and clipping of supported
solid polygon packets. Without opt-in, the existing Python path SHALL remain
the default and SHALL NOT require Taichi.

#### Scenario: Opt in independently
- **WHEN** a profiling launcher selects Taichi projection without selecting Taichi broad phase or exact tests
- **THEN** supported solid polygons use the Taichi CPU path and the other stages retain their selected behavior

#### Scenario: Default launch
- **WHEN** the projection option is not selected
- **THEN** projection uses Python without importing Taichi solely for projection

### Requirement: Projection preserves renderer output

For comparison inputs, accelerated projection SHALL match the Python path's
visibility, packet order, clipping, material behavior, and downstream sorting.

#### Scenario: Clipping and degeneracy
- **WHEN** solid polygons are fully visible, rejected, cross the near plane or viewport, touch boundaries, or become degenerate
- **THEN** both paths make the same visibility and cleanup decisions and preserve the same screen-vertex topology and order
- **AND THEN** corresponding screen and camera coordinates and depths agree within relative tolerance `1e-10` or absolute tolerance `1e-9`

#### Scenario: Mixed rendering input
- **WHEN** a scene contains solid polygons alongside image polygons, lines, text, billboards, or streams
- **THEN** unsupported packets retain their existing Python behavior and projected entries retain stable indices, materials, metadata, and relative order
- **AND THEN** downstream accepted edges, stable draw order, and cycle state match the Python reference

### Requirement: Projection fallback is observable

The renderer SHALL report actual accelerated and Python projection work and
SHALL preserve complete results if the selected backend cannot process input.

#### Scenario: Unsupported packet or capacity
- **WHEN** a packet or clipped result exceeds the accelerated path's supported geometry or capacity
- **THEN** Python evaluates that packet without dropping or truncating geometry
- **AND THEN** profiling reports the Python fallback count

#### Scenario: Backend failure
- **WHEN** a recognized initialization or execution failure prevents a complete accelerated batch
- **THEN** partial results are discarded, the affected batch is recomputed in Python, and the failure and actual backend usage are reported
- **AND THEN** subsequent rebuilds do not silently claim acceleration

### Requirement: Projection comparisons include complete costs

The profiling workflow SHALL compare projection modes using matching inputs and
report stage and full-rebuild costs separately from initialization and first use.

#### Scenario: Measure representative scenes
- **WHEN** Python and one- and eight-thread Taichi CPU modes run representative temple views and clipping fixtures
- **THEN** reports identify workloads, actual backend counts, packing and output reconstruction costs, warm samples, initialization, first use, and parity results
- **AND THEN** the measurements do not treat isolated stage timings as interactive FPS
