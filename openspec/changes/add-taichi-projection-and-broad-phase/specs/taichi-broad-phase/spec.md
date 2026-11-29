# Spec Delta

## Purpose

Provide optional accelerated broad-phase candidate generation while preserving
polygon ordering and existing Python sorting behavior.

## ADDED Requirements

### Requirement: Optional broad-phase acceleration

The renderer SHALL offer opt-in Taichi CPU acceleration for sweep-and-prune
candidate generation. Without opt-in, the existing Python strategy SHALL remain
the default and SHALL NOT require Taichi.

#### Scenario: Opt in independently
- **WHEN** a profiling launcher selects Taichi broad phase without selecting Taichi projection or exact tests
- **THEN** the sweep-and-prune broad phase uses Taichi for supported workloads and other stages retain their selected behavior

#### Scenario: Other candidate strategy
- **WHEN** all-pairs is selected instead of sweep-and-prune
- **THEN** its existing behavior is preserved and profiling does not label it as accelerated sweep-and-prune

### Requirement: Candidate generation preserves sorting

For comparison inputs, accelerated broad phase SHALL preserve the reference
candidate pairs and their order, as well as downstream ordering behavior.

#### Scenario: Diverse overlap patterns
- **WHEN** both paths process sparse, dense, equal-boundary, degenerate, and real-scene projected inputs
- **THEN** they produce identical ordered candidate pairs, candidate and active-pair counters, accepted edges, stable draw order, and cycle state

#### Scenario: Coplanar filter
- **WHEN** the coplanar edge filter is enabled or disabled with accelerated broad phase
- **THEN** the filtered candidates and downstream sorting agree with the corresponding Python configuration

### Requirement: Broad-phase fallback is observable

The renderer SHALL report actual broad-phase backend usage and preserve complete
candidate output if the accelerated backend cannot complete the workload.

#### Scenario: Capacity exceeded or backend fails
- **WHEN** candidate generation exceeds a supported capacity or a recognized backend failure occurs
- **THEN** incomplete accelerated output is discarded and Python generates the complete batch
- **AND THEN** profiling identifies the fallback and diagnostic rather than reporting accelerated success

### Requirement: Broad-phase comparisons include complete costs

The profiling workflow SHALL compare candidate-generation modes with matching
inputs and report warm stage and full-rebuild costs separately from first use.

#### Scenario: Compare representative workloads
- **WHEN** Python and one- and eight-thread Taichi CPU modes process fixed sparse, dense, default-temple, and wide-temple workloads
- **THEN** reports identify candidates, backend coverage, packing and output reconstruction costs, warm samples, initialization, first use, and parity results
- **AND THEN** dense cases remain bounded without silently dropping pairs

### Requirement: Independent stage combinations share the runtime

The interactive profiling workflow SHALL allow the CPU projection, broad-phase,
and exact-test backends to be selected individually or together with one shared
Taichi CPU runtime and a consistent thread count.

#### Scenario: Combined CPU stages and reload
- **WHEN** multiple Taichi CPU stages are enabled in an interactive profiling launcher
- **THEN** they share a single initialized runtime across rebuilds and world reloads
- **AND THEN** profiling identifies each stage's actual backend and fallback separately

#### Scenario: Incompatible Vulkan selection
- **WHEN** a CPU Taichi projection or broad-phase option is combined with the existing Vulkan exact-test option
- **THEN** the launcher rejects the incompatible selection with an actionable diagnostic before starting the renderer
