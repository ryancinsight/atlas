# ADR 0075: Cartesian grid geometry ownership

- Status: Accepted
- Date: 2026-12-07
- Related: [ADR 0042](0042-acquisition-coordinate-map-seam.md), [ADR 0055](0055-continuum-domain-decomposition.md)
- Provider: [Gaia Cartesian 0.1.8](https://crates.io/crates/gaia-cartesian/0.1.8), [Gaia Mesh 0.8.3](https://crates.io/crates/gaia-mesh/0.8.3)

## Decision

Gaia owns reusable Cartesian grid geometry. Extend the existing
`gaia-cartesian` leaf crate for implicit regular grids. Keep mesh construction
and explicit topology in `gaia-mesh`. A shared grid describes physical sampling
geometry without allocating field data or requiring either mesh connectivity
or a solver dependency.

Use one implementation per geometric operation. Give distinct conventions
explicit entry points, such as a half-open containing cell, an upper-face
inclusive containing cell, and a nearest sample. A grid interface must state
what index zero denotes, the physical unit and frame, what happens on the
outer face, and the physical axis order. Adapters handle the transformation to
the caller's storage order and convert Aequitas lengths at the unit boundary.
Leto remains the owner of tensor and stride layout.

## Repository inventory

| Consumer | Existing geometry | Migration seam |
| --- | --- | --- |
| Hyperion and its Kwavers and Atlas photon callers | [`gaia-cartesian` through `hyperion-photon-mc`](https://github.com/ryancinsight/hyperion/pull/143) | Already share half-open, origin-zero local voxel location, face crossing and adjacency. Hyperion provides typed transport inputs and owns packet physics. |
| Kwavers acoustics | [`kwavers-grid::Grid` and `CoordinateSystem`](https://github.com/ryancinsight/kwavers/tree/main/crates/kwavers-grid/src) | [Kwavers #1653](https://github.com/ryancinsight/kwavers/pull/1653) uses Gaia for translated geometry. [Kwavers #1655](https://github.com/ryancinsight/kwavers/pull/1655) uses its centered and nearest-sample primitives for CBS, breast UST, waveform, and therapy grids. [Kwavers #1657](https://github.com/ryancinsight/kwavers/pull/1657) uses Gaia's Aequitas-length arithmetic for Cartesian scan conversion and localization candidates. [Kwavers #1658](https://github.com/ryancinsight/kwavers/pull/1658) uses Gaia for transcranial UST slice and volume sample positions and lookup. [Kwavers #1659](https://github.com/ryancinsight/kwavers/pull/1659) uses Gaia for Cartesian and axisymmetric sample coordinates, physical extents, and endpoint lookup. Cylindrical medium projection prepares the shared geometry once for its sampling loops. [Kwavers #1661](https://github.com/ryancinsight/kwavers/pull/1661) completes audited forward-coordinate and reconstruction lookups and pairs node positions with nearest-sample lookup and cell centers with containing-cell lookup. [Gaia #363](https://github.com/ryancinsight/gaia/pull/363) adds owning Aequitas-typed node-anchored and centered lattices. [Kwavers #1707](https://github.com/ryancinsight/kwavers/pull/1707) uses the published owning grid for breast UST acquisition, direct-field diagnostics, and padded 2-D waveform geometry. Kwavers owns its acoustic stencil, PML, and wavenumber policy. |
| RITK | [`CartesianGridGeometry<D>`](https://github.com/ryancinsight/ritk/blob/main/crates/ritk-spatial/src/grid_geometry.rs) | [RITK #1264](https://github.com/ryancinsight/ritk/pull/1264) uses Gaia for Cartesian point transforms and finite direction inversion. [RITK #1265](https://github.com/ryancinsight/ritk/pull/1265) extends that provider to label-image parcellation with Aequitas lengths. [RITK #1266](https://github.com/ryancinsight/ritk/pull/1266) uses Gaia for nearest-voxel assignment. [RITK #1269](https://github.com/ryancinsight/ritk/pull/1269) uses Gaia to prepare oriented Cartesian coefficients for CPU and Coeus batch transforms. RITK retains tensor-axis to LPS mapping, prepared inverse reuse, and the acquisition maps under ADR 0042. |
| Helios | [`VoxelGrid<T>`](https://github.com/ryancinsight/helios/blob/main/crates/helios-domain/src/grid.rs) | [Helios #256](https://github.com/ryancinsight/helios/pull/256) uses Gaia's Aequitas-typed sample shape and spacing. Helios applies its Leto quaternion pose in millimetres and retains the exact reciprocal scaling used at voxel faces. |
| Harmonia | [`GridGeometry<T, RANK>`](https://github.com/ryancinsight/harmonia/blob/main/src/field/geometry.rs) | [Harmonia #138](https://github.com/ryancinsight/harmonia/pull/138) uses Gaia’s validated Aequitas shape and orthonormal frame. Harmonia owns coupled-field exchange. |
| CFDrs | [`StructuredGrid2D`](https://github.com/ryancinsight/CFDrs/blob/main/crates/cfd-2d/src/grid/structured.rs), [finite-difference `Grid2D`](https://github.com/ryancinsight/CFDrs/blob/main/crates/cfd-2d/src/schemes/grid.rs) | [CFDrs #794](https://github.com/ryancinsight/CFDrs/pull/794) validates stretched faces through Gaia. [CFDrs #795](https://github.com/ryancinsight/CFDrs/pull/795) shares native MAC queries, nodal and cell-centered coordinates, and cell adjacency with Gaia. [CFDrs #796](https://github.com/ryancinsight/CFDrs/pull/796) uses Gaia for indexed element owners and packed unstructured adjacency. [CFDrs #799](https://github.com/ryancinsight/CFDrs/pull/799) reuses Gaia adjacency for adaptive-grid marking and coarsening and returns Aequitas length for effective spacing. CFD owns ghost layers, staggered velocity placement, boundary conditions and refinement policy. |
| Apollo | Periodic one- and three-dimensional NUFFT grid metadata | [Apollo #762](https://github.com/ryancinsight/apollo/pull/762) uses Gaia for periodic extents with Aequitas spacing and length. Apollo defines Fourier sampling and wraps the physical extent at one complete period. |
| Metis | Mesh-backed viewer | [Metis #628](https://github.com/ryancinsight/metis/pull/628) aligns the viewer’s Gaia Mesh dependency with the workspace. |

Exact integer PCB routing lattices, solver wavenumber tables, and GPU dispatch
grids have separate contracts. A shared name alone supplies no geometric
equivalence.

## Rollout and acceptance

1. Remove duplicate coordinate calculations behind the existing public
   entry points. Preserve each public face policy and identify numerical
   disagreement at rounded boundaries in focused tests.
2. Extend Gaia with the translated-axis operations required by Kwavers,
   using the existing local traversal as the compatibility baseline. Verify
   nonzero origins, anisotropy, singleton axes, invalid inputs, and the
   floating-point neighbors of each face. Publish the provider revision
   before migrating registry consumers. Delete the superseded Kwavers
   implementation when its tests pass against the provider.
3. Qualify the oriented Cartesian map against RITK and Helios independently.
   Use unequal dimensions and spacings, rotated and reflected frames where
   admitted, and independent index/world and layout fixtures. Confirm
   rejected singular frames, axis permutations, and units at each boundary.
   Reuse shape and frame primitives in Harmonia and CFDrs where their
   contracts match.
4. For each migration, verify the same public entry points, dependency source,
   and representative numerical outputs before updating Atlas gitlinks.
   Record allocation and throughput comparisons for hot lookup and traversal
   paths. Close a migration once the duplicate production arithmetic is
   removed and the consumer tests pass.
