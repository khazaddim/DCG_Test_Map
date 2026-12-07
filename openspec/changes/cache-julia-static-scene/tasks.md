# Tasks

## 1. Static input caching

- [x] 1.1 Add an explicit opt-in static/dynamic ownership and invalidation
  contract; verify unchanged objects are reused and changes cannot silently
  leave stale packets in focused tests.
- [x] 1.2 Cache eligible scene collection and Julia input buffers while
  preserving packet order and dynamic fallbacks; verify cache hits and misses
  with focused tests.
- [x] 1.3 Integrate the option with the demo launcher and world replacement;
  verify successful and failed reloads, camera-dependent objects, and the
  default uncached path in focused tests and document the launch command.

## 2. Parity and performance

- [x] 2.1 Check cached versus uncached Julia output across camera movement,
  avatar movement, clipping, edges, billboards, and reloads using focused
  parity tests.
- [x] 2.2 Measure matching cached and uncached demo workloads sequentially,
  including changing camera and avatar state; verify parity, record timing
  stages and conditions, and document the observed results and limitations.
