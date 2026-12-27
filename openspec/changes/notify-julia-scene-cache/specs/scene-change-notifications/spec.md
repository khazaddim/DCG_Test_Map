# Scene change notifications

## Purpose

Enable retained scene consumers to identify changes without repeatedly
inspecting every unchanged object.

## ADDED Requirements

### Requirement: Scene membership changes are observable
The scene SHALL expose changes to its object membership to retained-data
consumers.

#### Scenario: An object is added or removed
- **WHEN** an object is added to or removed from a scene
- **THEN** consumers can identify that the scene structure changed before reuse

### Requirement: Supported object changes are observable
The scene SHALL make changes to supported tracked objects observable to
retained-data consumers, including direct assignments and visibility changes.

#### Scenario: Avatar moves through direct assignment
- **WHEN** the position of a tracked avatar changes through direct assignment
- **THEN** consumers can identify the changed avatar without treating unchanged world objects as changed

#### Scenario: Nested mutable state changes
- **WHEN** supported tracked nested state is modified in place
- **THEN** consumers can identify the affected object before reusing its retained data

#### Scenario: An object belongs to multiple scenes
- **WHEN** a tracked object shared by multiple scenes changes
- **THEN** each affected scene makes the change observable to its consumers

#### Scenario: Multiple consumers
- **WHEN** multiple consumers independently observe a changed scene
- **THEN** observing a change in one consumer does not hide it from another

### Requirement: Unobservable state remains safe
Retained-data consumers SHALL avoid stale data for objects or nested values
whose changes cannot be reliably observed.

#### Scenario: Untrackable renderable or mutable value
- **WHEN** an object or relevant nested value cannot be reliably tracked
- **THEN** the consumer uses a safe dynamic or checking path for that data

### Requirement: Correct rendering after changes
The optional Julia cache SHALL preserve uncached rendering behavior across
scene changes, camera changes, and world replacement.

#### Scenario: Camera or avatar moves
- **WHEN** the camera or avatar moves
- **THEN** the rendered output matches the uncached path and camera-dependent data is refreshed

#### Scenario: World reload succeeds or fails
- **WHEN** a new world is successfully installed
- **THEN** the cache uses the new world's data
- **WHEN** a world reload fails
- **THEN** the active world and its valid cache remain usable

### Requirement: Measured demo comparison
The experiment SHALL compare cached and uncached Julia rebuild performance on
the available demo worlds under matching conditions and report the results
without treating a speedup as guaranteed.

#### Scenario: Comparing camera and avatar motion
- **WHEN** each demo is benchmarked with matching motion workloads
- **THEN** the report includes parity, per-demo total rebuild timing and percentage change, and relevant stage timings
