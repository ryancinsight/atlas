# Astrape Phase 0: proposed charter and qualification plan

Status: implementation authorized 2026-12-10; registration and release not qualified.
Decision: [Atlas #959](https://github.com/ryancinsight/atlas/issues/959).
This plan does not register a package or amend accepted ADRs prematurely.

## Bounded context and driver

Astrape is the electromagnetic balance owner for electrostatics, magnetostatics,
quasi-static induction, full-wave Maxwell and coherent electromagnetic sources.
The named product driver is RF and induction-heating simulation within the
Atlas multiphysics suite. First consumer: Kwavers, whose public Yee solver and
EM PINN residuals are documented in #959 and
[Kwavers #1748](https://github.com/ryancinsight/kwavers/issues/1748).
The old sources and photoacoustic wrapper do not constitute live consumers.

Astrape consumes Aequitas physical quantities, Eunomia scalar primitives,
Gaia geometry, Leto operators, Horae integration and Proteus constitutive
laws. Optional Hephaestus device execution, Apollo transforms and Athena
linear solvers follow the same inward direction. Harmonia coordinates the
exchange with thermal/acoustic domains. No direct dependency on Kwavers,
Hyperion, CFDrs or Asclepius is permitted. Hyperion retains optical transport;
Proteus owns material response laws and Astrape owns their field balance.

## Prerequisite candidates

- [Aequitas #250](https://github.com/ryancinsight/aequitas/pull/250):
  magnetic flux density rate; dimensional regression.
- [Horae #168](https://github.com/ryancinsight/horae/pull/168):
  separate staggered and synchronized time contracts; reversible-only
  Yoshida composition. Horae's current Aequitas minor version must be aligned
  with the released version selected for the composed consumer.
- [Leto #533](https://github.com/ryancinsight/leto/pull/533):
  rectangular second-order curl and positive transpose; fixed edge projection.
  Higher-order, fused and device kernels remain to be qualified.

These are draft candidates, not releases. Neither a native pass nor a runtime
benchmark is implied by opening a pull request.

## Phase 0 contract

- Use edge electric and face magnetic field arrays with staggered times.
  Enforce PEC tangential electric constraints as a projection P: forward
  curl C P and transpose P C^T. Use appropriate geometric/material mass
  weights, and qualify divergence of curl and discrete charge continuity.
- Validate grid sizes, shapes, materials, source support and a fixed stable
  timestep before allocation. No fallback to vacuum or ignored order.
- Use centered Ohmic conduction, signed impressed current density and typed
  peak/RMS deposition. Proteus supplies constitutive coefficients.
- A Hertzian dipole is a vector current source with compatible charge
  deposition; plane waves use complex transverse polarization and
  material-dependent propagation.
- CPML has stagger-specific electromagnetic profiles and bounded auxiliary
  strips. Negative-time Yoshida substeps cannot advance irreversible CPML,
  material relaxation or driven-source updates without separate analysis.
- Export Aequitas VolumetricPowerDensity; Harmonia exchanges conservative
  deposited power, not synchronized electromagnetic/acoustic timesteps.

## Independent acceptance gates

Run against actual Rust production paths, not merely standalone formulas:
vacuum and dielectric propagation, PEC cavity eigenfrequencies, discrete
adjoint/divergence identities, charge continuity, Fresnel coefficients,
conductive decay and skin depth, dipole angular pattern, polarization
quadrature, peak/RMS SAR and CPML reflection at oblique incidence.
Require order studies and error tolerances selected before execution,
f32/f64 qualification, allocation and throughput measurements, and native
backend parity when device execution is enabled.

## Kwavers migration

- #1748: remove migrated EM field/solver/source implementations only after
  provider qualification; leave optical/photoacoustic coupling in Kwavers.
- #1749: nondimensionalize coordinates and use Coeus derivatives; retain
  first-order vector residuals for heterogeneous media.
- #1750: explicit typed impressed current in Ampere residual and continuity.
- #1751: complex vector polarization, medium propagation and dipole model.
- #1752: reject invalid materials, CFL and unsupported orders; usable source API.
- #1753: remove unused defective photoacoustic wrapper after caller audit;
  use Hyperion fluence and Gaia geometry, and integrate acoustic energy
  with actual cell volume and local density and sound speed.

## Registration gate

Verify the crates.io name before creating the repository (ADR 0056).
The repository and first commit must contain a complete real, qualified
vertical slice, not an empty scaffold. Registry availability and native
qualification are still outstanding. Once qualified, the same delivery
unit updates ADR 0055/0056/0032/0030/0036, the charter, .gitmodules, stack
and naming tables, roadmap and architecture tests. Do not mark coverage
present until this gate passes. Merge and publishing remain separately gated.
