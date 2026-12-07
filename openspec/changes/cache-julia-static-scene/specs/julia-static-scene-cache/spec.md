# Julia static scene cache

## Purpose

Enable safe reuse of static scene data across Julia-rendered rebuilds while
preserving rendering correctness for moving and camera-dependent objects.

## ADDED Requirements

### Requirement: Optional static scene reuse
The renderer SHALL offer an opt-in static scene cache for the Julia pipeline,
and SHALL preserve the existing behavior when the option is not enabled.

#### Scenario: Rebuilding an unchanged static scene
- **WHEN** caching is enabled and a subsequent rebuild uses unchanged eligible static objects
- **THEN** their retained scene data is reused instead of being collected and packed again

#### Scenario: Cache disabled
- **WHEN** caching is not enabled
- **THEN** the existing Julia rendering path remains in use

### Requirement: Correct dynamic and camera behavior
The renderer SHALL reflect camera changes, avatar movement, and frame-dependent
objects without reusing stale projected or dynamic data.

#### Scenario: Camera or avatar moves
- **WHEN** the camera changes or the avatar moves
- **THEN** the rendered geometry, ordering, clipping, and occlusion match the uncached renderer

#### Scenario: Camera-dependent primitives
- **WHEN** a scene contains billboards or other frame-dependent objects
- **THEN** those objects are updated correctly rather than treated as static world data

### Requirement: Safe invalidation and reload
The renderer SHALL invalidate or replace retained data whenever its source is
no longer valid and SHALL preserve the active world after a failed reload.

#### Scenario: World changes
- **WHEN** the world, eligible objects, materials, visibility, or relevant options change
- **THEN** affected cached data is rebuilt or bypassed before rendering

#### Scenario: Reload fails
- **WHEN** a world reload fails
- **THEN** the active world and its valid cache remain usable

### Requirement: Measurable experiment
The experiment SHALL compare cached and uncached Julia rendering under matching
workloads and report correctness and end-to-end rebuild timings.

#### Scenario: Compare representative workloads
- **WHEN** the experiment runs representative static, camera-motion, and avatar-motion cases
- **THEN** it checks output parity and reports collection, packing, reconstruction, and total rebuild timings
