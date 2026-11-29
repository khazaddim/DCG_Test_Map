# Spec Delta

## Purpose

Mesh edge styling lets scene authors choose which edges of a triangle mesh are
drawn, and in which colour and thickness. A typical use is thick and thin
tabletop grid lines with no diagonals. These edges are hidden correctly by
nearer geometry without a separate line-occlusion pass.

## ADDED Requirements

### Requirement: Edge classes select per-edge styles

A triangle mesh SHALL accept an edge class for each edge of each triangle, plus
a mapping from edge class to edge style. An edge style SHALL specify colour and
thickness. A class mapped to no style SHALL draw no line.

Edges without a class SHALL behave exactly as they do today, including any
material outline. A mesh that uses no edge classes SHALL render exactly as it
does today.

#### Scenario: Grid and diagonal edges get different styles

- **WHEN** a mesh's grid-square sides are tagged `major` and `minor` with
  different thicknesses, and its diagonals are tagged with a class that maps to
  no style
- **THEN** the rendered frame contains lines for the major and minor edges in
  their own colour and thickness, and no line for any diagonal

#### Scenario: Unknown edge class is rejected

- **WHEN** a mesh tags an edge with a class that is not in its style mapping
- **THEN** creating or updating the mesh fails with an error naming the class

#### Scenario: Meshes without edge classes are unchanged

- **WHEN** a scene uses only meshes without edge classes
- **THEN** the drawn primitives and their order are identical to the current
  renderer's output

### Requirement: Existing accent edges can opt in to face-attached drawing

A mesh edge style SHALL offer a face-attached option. When a mesh's accent-edge
style enables it, every unique edge of the mesh SHALL be drawn as a
face-attached styled edge in that style, following all requirements of this
capability, instead of as a standalone world line. When the option is off,
accent edges SHALL keep their current behaviour.

#### Scenario: Rock edges switch without changing geometry

- **WHEN** a world turns on the face-attached option in its existing rock edge
  style and reloads
- **THEN** every rock edge is drawn once, attached to a visible owning face, and
  the line-occlusion stage processes no rock edge lines

### Requirement: Meshes can be authored from quads

The framework SHALL provide a way to build a triangle mesh from quads. Each
quad SHALL be split into two triangles. The edge added by the split SHALL be
tagged with a diagonal class. The four quad sides SHALL keep the classes the
author gave them.

#### Scenario: Quad diagonal is tagged automatically

- **WHEN** a mesh is built from one quad with all four sides tagged `grid`
- **THEN** the mesh has two triangles, its four outer edges are tagged `grid`,
  and its shared inner edge is tagged with the diagonal class

### Requirement: Styled edges need no line-occlusion pass

Styled mesh edges SHALL be drawn immediately after their owning face, in that
face's back-to-front position. Nearer geometry SHALL hide them in the same way
it hides the face's fill. Styled mesh edges SHALL NOT be submitted to the
world-line occlusion pass.

#### Scenario: A nearer object hides part of an edge

- **WHEN** a box stands in front of part of a styled grid edge
- **THEN** the edge's line is drawn before the box's faces, and the box covers
  the hidden part

#### Scenario: Grid edges add no line-occlusion work

- **WHEN** a scene's grid is drawn only with styled mesh edges
- **THEN** the line-occlusion stage processes no line segments for that grid

### Requirement: Each shared edge is drawn once per frame

An edge shared by two triangles of the same mesh SHALL be drawn at most once
per frame, using the shared edge's style. Its owner SHALL be the visible
adjacent face that is drawn later. Culled and fully clipped faces SHALL NOT own
edges. A shared edge SHALL be drawn as long as at least one adjacent face is
visible.

#### Scenario: Translucent shared edge is not doubled

- **WHEN** two visible triangles share an edge styled with a translucent colour
- **THEN** exactly one line is drawn for that edge in the frame

#### Scenario: Owner follows draw order

- **WHEN** the camera moves so that the other adjacent triangle is drawn later
- **THEN** the edge is drawn straight after that triangle instead

#### Scenario: Silhouette edge survives back-face culling

- **WHEN** one triangle adjacent to a styled edge is culled and the other is
  visible
- **THEN** the edge is drawn straight after the visible triangle

### Requirement: Clipped faces keep their original edges

When the near plane or the viewport clips a face, the visible parts of its
original styled edges SHALL still be drawn. Edges created by the clipping SHALL
NOT be drawn.

#### Scenario: Face crossing the near plane

- **WHEN** a styled triangle partly crosses the near plane
- **THEN** only the visible parts of its original edges are drawn, and the cut
  along the near plane has no line

#### Scenario: Face crossing the viewport edge

- **WHEN** a styled triangle extends past the viewport
- **THEN** its edges are drawn clipped to the viewport, and the viewport cut has
  no line

### Requirement: Accelerated projection produces the same edges

When the optional Taichi projection backend is active, the styled edges drawn
SHALL be identical to those drawn with Python projection, including their
coordinates, ownership, and order.

#### Scenario: Taichi projection parity

- **WHEN** the same styled-edge scene and camera are rendered once with Python
  projection and once with Taichi projection
- **THEN** both renders draw the same edge lines, at the same coordinates and
  in the same order

### Requirement: Legacy edge drawing can be selected for comparison

The profiling launchers SHALL accept `--legacy-mesh-edges`. With it, the
renderer SHALL draw every styled and face-attached edge as a standalone world
line that goes through line occlusion, with the same colour and thickness,
without changing the world. Edges whose class maps to no line SHALL still not
be drawn. The setting SHALL be recorded in render telemetry.

#### Scenario: Same world, old drawing method

- **WHEN** a profiling launcher starts with `--legacy-mesh-edges`
- **THEN** styled edges appear as world lines processed by line occlusion,
  no styled edge segments are emitted, and telemetry reports
  `legacy_mesh_edges` as on

#### Scenario: Legacy accent edges match today's output

- **WHEN** a mesh with a `face_attached` accent style is rendered with the
  legacy option
- **THEN** its lines are the same as those drawn for the same style without
  `face_attached` before this change

#### Scenario: Default runs use face-attached drawing

- **WHEN** a profiling launcher starts without `--legacy-mesh-edges`
- **THEN** styled edges are drawn face-attached and telemetry reports
  `legacy_mesh_edges` as off
