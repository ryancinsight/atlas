# ADR 0026: Promote Tyche uncertainty-quantification foundation

- Status: Accepted
- Date: 2026-07-20
- Integrated consumer: Kwavers, 2026-07-22
- Class: `[arch]` `[minor]`

## Context

CFDrs, Kwavers, and Helios each carried private copies of
uncertainty-quantification (UQ) vocabulary: parameter spaces, Latin
hypercube designs, ensemble execution, online moments, correlation
screening, calibration, and reproducible seed law. The shared shape
recurs across the three integrators along with the same correctness
contract — a study must replay bit-identically regardless of Moirai
scheduling, sampling must remain inside the recorded bounds, and
statistics must report typed absence rather than silent `NaN`.

Moirai owns scheduling and runtime lifecycle. Consus owns stores,
formats, compression, and durability. Domain packages own their
physics and model semantics. Reimplementing study identity, sampling
laws, ensemble statistics, and calibration in each integrator violates
provider-first ownership and SSOT. Eunomia owns the scalar contract;
Aequitas owns dimensional units, which Tyche uses only for tagged
endpoint scalars when a domain model composes a real-valued response.

## Decision

Promote public package `tyche` as the Atlas owner for reproducible
uncertainty studies. Phase 0 is one workspace with four crates:
`tyche-core` (`no_std + alloc`, no runtime or persistence dependency),
`tyche-moirai` (borrowed scoped execution), `tyche-consus` (validated
Store adaptation), and the `tyche` facade.

Phase 0 provides validated parameter spaces, counter-stream
random-access Latin hypercube designs, index-addressed ensemble
execution, online moments, correlation screening, finite-sample
split-conformal calibration, and provider adapters for Moirai and
Consus.

`tyche-core` is `no_std + alloc`, `#![forbid(unsafe_code)]`, and
`#![deny(missing_docs)]`. `Parameter`, `Study`, and `ArtifactKey` use
`Cow<str>` for one borrowed/owned API. Numeric widths are const
generics. `StudyModel::Response<'a>` is a GAT so the statically
dispatched reducer consumes it before its borrow ends. Designs,
models, reducers, scalar precision, variance policy, and Moirai chunk
width monomorphize without algorithm-path vtables.

### Dependency direction

```text
tyche-core ──> eunomia
tyche-moirai ──> tyche-core
             ──> moirai
tyche-consus ──> tyche-core
             ──> consus
tyche ──> tyche-core
      ──> tyche-moirai
      ──> tyche-consus
```

`tyche-core` depends on Eunomia only. The provider adapters pull Moirai
and Consus; the facade composes them. The core never carries a runtime
or persistence dependency.

## Migration plan

1. Publish Tyche Phase 0 and register its fetched remote-default
   gitlink (done at master HEAD `7898899`).
2. Migrate one consumer UQ site at a time in dependency order. Each
   integrator increment adopts the Tyche design and removes the local
   LHS, moments, and calibration in the same vertical slice; no adapter
   or compatibility shim lands. Kwavers completes this step through PRs #298
   and #304; other consumers remain independently scoped increments.
3. Extend sampling breadth and UQ breadth only after each new estimator
   has its scenario, replay law, and consumer overlap recorded and
   independently verifiable.

## Theorems and evidence

Tyche ADR 0001 owns the formal statements, proof obligations, and
rejected alternatives:

- Latin hypercube permutation: for sample count `n`, each dimension
  uses stride `a` coprime to `n` and offset `b`; the affine map
  `pi(i) = a*i + b (mod n)` is a permutation, hence
  `x_i = (pi(i) + u_i)/n`, `0 <= u_i < 1`, places one point in every
  stratum.
- Counter-addressed replay: jitter depends only on
  `(seed, index, dimension)`, so Moirai scheduling cannot reorder
  inputs or output slots.
- Welford recurrence: stores the mean and centered sum; population
  variance divides by `n`, sample variance by `n - 1`. The
  zero-sized variance policy makes singleton sample variance a typed
  error instead of `NaN`.
- Squared Pearson screening lies in `[0, 1]` by Cauchy-Schwarz and is
  deliberately not called Sobol.
- Split-conformal calibration uses corrected rank
  `ceil((n + 1)(1 - alpha))`, capped at `n`.

Revision `7898899` passed format, `no_std` for `tyche-core`,
warning-denied Clippy, workspace nextest over `--all-features`,
doctests, warning-denied rustdoc, the `reproducible_study` example,
and cargo-deny. Zero-sized `SplitMix64`, `StandardNormal`,
`PopulationVariance`, and `SampleVariance` were asserted; the Latin
hypercube stores `O(PARAMETERS)` coefficients, and repeated core
sampling and statistics allocate nothing.

The package is `publish = false`; no `cargo-semver-checks` baseline
exists against a prior registry release. SemVer comparison begins from
this public Git contract.

Kwavers PR #304 extends the consumer migration to physical collocation. One
Tyche `Design` collector serves counter, Latin-hypercube, and Sobol inputs;
validated rectangular, disk, and ball transforms preserve exact cardinality
without rejection or an intermediate design matrix. Exact head
`cc382dbc2243678fef55101aa106e9f8d7ad7bbf` passes ordinary CI
`29875284052`, architecture validation `29875284007`, and legacy audit
`29875283982`. Kwavers ADR 043 owns its mapping proofs, allocation evidence,
public migration, and evidence limits. PR #308 closes the consumer record as
fetched default `402d9695`.

## Rejected alternatives

- Consumer-owned UQ libraries duplicate replay laws, sampling designs,
  singleton handling, and calibration across three integrators.
- Tyche-owned scheduling or persistence forks Moirai and Consus
  contracts.
- A Tyche dependency on Coeus couples a measurement vocabulary to a
  specific backend stack and breaks the layered ownership.
- A graph-coupled study schema in Phase 0 speculates about Consus
  transactional stores that are not yet committed.

## Consequences

- Atlas records 22 public packages once the Tyche gitlink is recorded
  at `7898899` (peer commits `feed3bc`, `edf99e4`).
- Consumer migrations proceed as dependency-ordered vertical slices
  owned by the respective integrator claim streams.
- Phase 0 excludes random-access Sobol, runtime-dimension views,
  categorical and weighted sampling, versioned distribution vectors,
  deterministic bootstrap, Morris, and true Saltelli Sobol estimators;
  a versioned Consus study schema waits for a Consus transaction
  capability. No excluded capability is represented by a stub or
  compatibility shim.

## Proposed v1 expansion (2026-12-05)

The maintainer has requested Tyche expand from reproducible uncertainty studies to the
canonical domain-neutral statistics, probability, inference and uncertainty-propagation
provider for Atlas. See [Tyche roadmap PR #173](https://github.com/ryancinsight/tyche/pull/173).
This section records the intended coordination boundary; individual capabilities and
dependency changes remain subject to reviewed implementation and exact-source evidence.
The accepted Phase 0 statements above are historical, not a claim that this new scope
is already implemented.

- Tyche owns estimator semantics, sample/population/weighted covariance, distribution
  functions, inference, resampling algorithms, error/uncertainty budgets, and linear
  and nonlinear propagation. Consumers retain physical/measurement models, selection
  of statistical methods and coverage policy, clinical interpretation, and calibration
  sources. Aequitas retains SI and non-SI dimensions; Eunomia retains scalar primitives.
- Leto and Coeus retain native array/tensor execution, axis semantics, device residency
  and differentiation. Athena owns numerical factorization and solves. Tyche Core
  stays no_std + alloc without runtime/persistence or a direct dependency on those
  tensor/solver stacks. Integration adapters and caller-supplied Jacobians/factorizations
  require acyclic graph review. Moirai retains execution and Consus persistence.
- Inventory every active member at its pinned and fetched default source, including
  existing consumer migrations, justified numerical/device exceptions and duplicate
  statistical functions. Initial candidates are Kwavers bootstrap intervals and error
  propagation, CFDrs general statistics and robustness, RITK image-independent
  estimators, and Helios uncertainty/tally calculations. Other members require
  inspection before assignment. Do not migrate domain-specific metrics by name alone.
- For each migration, qualify the provider first, pin the reviewed artifact, replace
  the consumer implementation and delete the redundant algorithm in the same vertical
  slice. Preserve native execution, units, estimator intent, replay and performance;
  measure allocation and throughput. Require independent red/green value regressions
  and document assumptions and unsupported cases. No silent compatibility alias for
  an incorrect result.
- Add covariance-aware first-order and joint-distribution nonlinear propagation with
  reference to JCGM 100/101/102 and GUM-6. Keep measurement uncertainty, discretization
  error, roundoff, bias and model discrepancy separately identified. Correlation and
  shared calibration inputs must not be silently discarded. Do not claim metrological
  compliance without the appropriate reference and verification.
- Preserve Atlas incoming F01/F04/F11 and outgoing F22 handoffs, private adapter
  boundaries and existing release gates. The Tyche Core roadmap owns local package
  version numbers (0.5.x compatible repairs, 0.6–0.11 capability sprints, beta/RC/1.0).
  Record actual consumer acceptance before updating Atlas gitlinks. Do not mark
  planned capabilities as delivered or publish unqualified artifacts.

## Core 0.6.0 registry receipt (2026-12-07 UTC)

The independently installable public distribution is now
[`tyche-core 0.6.0`](https://crates.io/crates/tyche-core/0.6.0);
the facade and private adapters retain their separately qualified distribution.
The previous Phase 0 distribution statement above is historical.

- Released source: [`976c85affbff0d66e8ade3184ca3d08e4eb31afa`](https://github.com/ryancinsight/tyche/commit/976c85affbff0d66e8ade3184ca3d08e4eb31afa);
  [Tyche #205](https://github.com/ryancinsight/tyche/pull/205).
- [Trusted publication](https://github.com/ryancinsight/tyche/actions/runs/47751499471/job/146406303118)
  and [independent fresh registry consumer](https://github.com/ryancinsight/tyche/actions/runs/47751499471/job/146406492767)
  both succeeded. Archive SHA-256:
  `481e5499c71b60c8255eda9de74309fbb247066e4534d7b89067bec25c011d8e`.
  The consumer verified the lock checksum and archived source revision and ran the numerical/replay reference.
- [Exact default-branch CI](https://github.com/ryancinsight/tyche/actions/runs/47751499200)
  passed 130 nextest cases and 22 doctests; [mutation qualification](https://github.com/ryancinsight/tyche/actions/runs/47751498813)
  caught eight viable mutants in each ordinary and scratch lane, four unviable each.
- F22 product handoffs now target the registry artifact in
  [Helios #253](https://github.com/ryancinsight/helios/pull/253),
  [CFDrs #624](https://github.com/ryancinsight/CFDrs/pull/624) and
  [Kwavers #1635](https://github.com/ryancinsight/kwavers/pull/1635).
  These are pending consumer acceptance, not merged product qualifications.
  Stream version 2 is intentionally incompatible with stream version 1 replay.
- Release authorization is distinct from complete Atlas acceptance: actual
  workstation configuration, isolated correlation measurements, and ADR 0007
  owner acceptance remain outstanding (Tyche #209 and backlog). Do not infer
  completion of M-uq-closure/M-statistics from the registry receipt.
  Coordinate the gitlink with Atlas #910 only after consumer acceptance;
  this record does not advance a gitlink or regenerate the stack overlay.

## Relates to

- ADR 0002: heterogeneous topology law — Tyche Phase 0 stays inside
  the bounded UQ role.
- ADR 0005: Eunomia scalar SSOT — Tyche consumes the real scalar
  contract.
- ADR 0023: Harmonia coupling promotion — Tyche studies can wrap a
  Harmonia-partitioned model as one of many response reducers.
- ADR 0025: Proteus material-property promotion — Tyche can sweep
  Proteus material parameters without crossing ownership boundaries.
- `repos/tyche/docs/adr/0001-reproducible-study-boundary.md`:
  canonical Tyche-side contract, replay laws, proof obligations, and
  evidence limits.
