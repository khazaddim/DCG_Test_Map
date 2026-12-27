# Proposal

## Why

The experimental Julia static cache avoids repeated packing, but checking
every object's state on each rebuild can outweigh those savings in large
worlds. Change notifications may allow unchanged world data to be reused
without repeatedly inspecting every object.

## What Changes

- Track supported scene membership and object changes as they happen, keeping
  moving and camera-dependent objects separate from unchanged world data.
- Use those notifications to reduce repeated static packet and packed-buffer
  checks in the opt-in Julia cache, while preserving safe fallbacks for
  changes that cannot be observed.
- Verify rendering parity and compare cached and uncached Julia rebuild times
  for all available demo worlds, reporting regressions as well as improvements.

## Capabilities

### New Capabilities

- `scene-change-notifications`: Reliable scene and supported object change
  tracking for consumers that retain scene-derived data.

### Modified Capabilities

None.

## Impact

- Retained scene and supported primitive mutation handling, including the
  avatar and mutable nested fields.
- Experimental Julia packet and packed-buffer cache, demo workload tests,
  benchmark reports, and documentation.
- Existing default rendering remains unchanged; no new dependency is expected.
