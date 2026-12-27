# ADR 0079: Optimization ownership: Daedalus

- Status: Accepted
- Date: 2026-12-27
- Class: `[arch]`
- Relates to: [ADR 0056](0056-new-construction-promotion-path.md),
  [ADR 0062](0062-iterative-solver-and-preconditioner-ownership.md),
  [ADR 0073](0073-eunomia-leto-coeus-vertical-consolidation.md),
  [athena:0005](https://github.com/ryancinsight/athena/blob/main/docs/adr/0005-release-scope.md)
  (release scope: nonlinear solver policy is an Athena non-goal)

## Context

Nonlinear optimization has two implementations and three conflicting
ownership texts, and no owner:

- `leto-ops::application::optimization` declares itself "SSOT for the
  Atlas simulation stack" over exactly one optimizer — an `f64`-slice
  L-BFGS with an Armijo search and the externally-driven `LbfgsMemory`
  API that kwavers' acoustic and elastic full-waveform inversion consume
  in production.
- The provider table assigns "optimizers" to `coeus`, and `coeus-optim`
  carries a second, independent L-BFGS — scalar-generic (`f32`/`f64`),
  strong-Wolfe search, richer termination vocabulary — with **no
  consumers anywhere in the Atlas**.
- leto's own repo README assigns optimizers to Coeus and describes
  leto's `stateful_update` optimizer rules as a conformance oracle,
  "not production optimizer ownership" — so the conflict is also
  leto against leto.

The adjudication packet of 2026-12-27 verified these facts against live
trees and tested the remaining candidate homes. Athena is excluded by
its own charter in four places (athena:0005 non-goals, its README
roadmap and ownership boundary, athena:0001's rejected alternatives):
nonlinear solver policy arrives there only when a second concrete
residual/Jacobian consumer establishes the contract, and L-BFGS — one
consumer, with its contract already written — is not that trigger.
Every other member is excluded by enumeration or silent. The choice was
therefore never leto *or* Coeus on the merits of the two texts; both
texts are wrong about the shape of the domain, because the domain is a
class — objective-driven optimization — that neither a linear-algebra
substrate nor the autodiff stack's training crate describes. The class
gets its own home.

## Decision

**1. A new repository, Daedalus, owns nonlinear optimization.**
Daedalus owns objective-driven optimizers, their line searches, and
their convergence/termination contracts. The crates.io package is
`daedalus-optim`; the library crate is `daedalus` (Daedalus ADR 0001,
following the `prometheus-kinetics` precedent: the plain name is owned
by an unrelated project).

**2. The solver/optimizer boundary is drawn by what drives the
iteration.**

- A **solver** solves a posed system — find `x` with `F(x) = 0` or
  `Ax = b`. Its iteration is driven by the residual; it terminates on a
  residual tolerance. Solvers are **Athena's** home, including the
  linear least-squares solvers (LSQR/LSMR), which are linear algebra.
- An **optimizer** extremizes an objective — find `argmin f(x)`. Its
  iteration is driven by objective value and gradient; it terminates on
  stationarity/optimality. Optimizers are **Daedalus's** home, including
  nonlinear least-squares fitting (Gauss–Newton / Levenberg–Marquardt
  as optimization) and quasi-Newton methods, even though those
  internally approximate solver machinery.

Seam rule: residual-driven → Athena; objective-driven → Daedalus. A
method that poses the gradient equations and solves them (JFNK-style)
keeps its Newton loop with the objective's owner — Daedalus — and
consumes Athena only for the inner linear solve. This mirrors the split
athena:0005 already draws for Jacobian-free Newton–Krylov, where the
Newton loop belongs to the consumer and Athena supplies the Krylov
solve. Daedalus does not own equation solving; Athena does not own
objective extremization. Neither repo duplicates the other's side of
this line.

**3. L-BFGS migrates from both current homes.** Daedalus's founding
release carries both implementations, reconciled into one crate without
dropping either's distinctive capability:

- the externally-driven memory/direction API (`LbfgsMemory`, `minimize`,
  Armijo search, `f64` slices) from leto-ops — as `daedalus::armijo`;
- the whole-problem driver (`lbfgs()` over `SmoothObjective`,
  strong-Wolfe search, `f32`/`f64` genericity, `LbfgsTermination`) from
  coeus-optim — as `daedalus::wolfe`.

Both ports keep their numerics and their test suites. Unifying the two
drivers behind one history core is numerics-changing work and was not
smuggled into the founding migration; it landed separately as slice 1
(Daedalus PR #6), which puts both drivers on one curvature-history core
with the acceptance policy as a type parameter. leto #494 (the absolute
curvature cutoff `sᵀy > 1e-12` in the Armijo driver's `push`) travels
with the code, is re-filed against Daedalus as daedalus #5, and is
answered in slice 1 by the scale-invariant relative-curvature policy
(the legacy absolute policy is retained as a named policy so the
original stall stays reproducible).

**4. The Coeus line.** `coeus-optim` is two families wearing one crate
name, and the boundary splits them by the seam rule:

- **Moves to Daedalus** (migration slice 2, after the L-BFGS founding):
  the objective-driven family — the `Objective`/`SmoothObjective`
  problem contracts (founding release: already ported with the Wolfe
  driver, as `daedalus::objective`), `least_squares` (damped Gauss–Newton and
  `levenberg_marquardt` / `batched_levenberg_marquardt`, including the
  bounded variant), and the `minimize` family behind the `Minimizer`
  surface. These own their iteration, evaluate an objective at trial
  points of their own choosing, and terminate on optimality criteria;
  their scalar surface is host slices, not Coeus tensors, so they are
  portable without dragging the autodiff stack behind them.
- **Stays in Coeus:** the first-order training family behind the
  `Optimizer` trait — SGD, Adam, AdamW, RMSProp, AdaGrad — plus
  learning-rate schedulers and gradient clipping. These do not evaluate
  an objective and do not judge convergence: they consume gradients
  Coeus's autodiff accumulated into named `Parameter`s and update them
  in place, inside a training loop the caller owns. They are the
  differentiation layer's downstream, which the December 25 layered
  rule already assigns to Coeus, and they are trait-bound to Coeus
  tensors and parameters in a way the objective-driven family is not.
  "Optimizer" in a crate name does not make a parameter-update rule an
  optimizer in this charter's sense; the test is who owns the iteration
  and the convergence judgment.

Coeus keeps autodiff, NN orchestration, and backend selection, and
becomes a Daedalus *consumer* for its objective-driven needs when
slice 2 lands.

**5. The Leto line.** leto-ops keeps dense linear algebra, layouts, and
its application kernels (special functions, interpolation, signal), and
keeps the `stateful_update` optimizer rules as the CPU conformance
oracle for Hephaestus — its README's own description, now the settled
one. The `application::optimization` module is deprecated when Daedalus
0.1.0 publishes and removed once kwavers' re-point release ships. The
module's "SSOT for the Atlas simulation stack" sentence and the
solver's "canonical (SSOT)" doc line are withdrawn by the deprecation,
not argued with.

**6. The scalar contract.** Daedalus 0.1.0 is not dependency-free: the
founding crate depends on Eunomia 0.13.17 and thiserror, and its shared
numeric types come directly from Eunomia in the objective-driven path
(Daedalus ADR 0001) — Eunomia owns the datatype vocabulary (ADR 0005).
Slice 1 (Daedalus PR #6) then re-bases the drivers' slice arithmetic on
the leto-ops scalar contract: `ObjectiveScalar` is a blanket
implementation over `leto_ops::RealScalar` (leto-ops 0.60.0), and the
crate's private dense helpers are deleted in favour of that surface,
which routes the slice reductions through hermes-simd. The direction
stays acyclic: leto-ops does not depend on Daedalus.

## The new-construction gate

| ADR 0056 condition | Evidence |
| --- | --- |
| 1. Unowned, stated context | Optimization is claimed by two members and owned cleanly by neither; the adjudication packet (2026-12-27) verifies both implementations, both charter claims, and every alternative home. Daedalus owns objective-driven optimization; Athena keeps residual-driven solving, Leto keeps linear algebra, Coeus keeps autodiff and training-loop update rules |
| 2. Named driver | The L-BFGS adjudication itself, plus kwavers FWI's externally-driven requirement: the one production consumer's API shape exists in only one of the two implementations, so any ruling that picked a single existing home either stranded the consumer or deleted the richer implementation |
| 3. First consumer | kwavers — its three call sites (the `kwavers-math` re-export, acoustic FWI `quasi_newton.rs`, elastic FWI `inversion.rs`) re-point to `daedalus::armijo` in the founding delivery. Coeus follows as a consumer in slice 2 |
| 4. Complete vertical slice | Both L-BFGS drivers ported with their test suites; the founding crate (founding HEAD `faf981d`) builds and passes 19/19 tests on its founding dependencies (eunomia 0.13.17, thiserror), clippy-pedantic clean, docs clean. Slice 1 (PR #6) re-bases both drivers on the leto-ops `RealScalar` contract and one history core, passing 30/30 |
| 5. Analytical oracle | The ported suites are the oracles: closed-form quadratics and the quartic well, Rosenbrock to its published minimum, and the slice driver's two-loop-after-wrap test against an independent textbook reference implementation |
| 6. Inward, acyclic direction | At founding Daedalus depends on Eunomia (and thiserror) only; slice 1 adds the leto-ops edge (decision 6). Consumers depend on Daedalus; neither Eunomia nor leto-ops depends back — the direction stays inward and acyclic |
| 7. One delivery | The repo, this ADR, the provider-table and registration edits, the naming row, the kwavers re-point, and both deprecations move in one change set |

## Migration sequence

1. **Found**: Daedalus founded with both L-BFGS drivers as
   `daedalus::armijo` and `daedalus::wolfe`, its ADR 0001 founding
   contract, README charter, and CI (founding HEAD `faf981d`).
2. **Create and register**: `ryancinsight/daedalus` created and the
   founding commit pushed; land the atlas registration change set —
   this ADR, the provider-table edits (Coeus row loses "optimizers" and
   the conflict note; a new Optimization row names Daedalus; summary,
   domain, naming, and capability rows follow), the `repos/daedalus`
   gitlink and `.gitmodules` entry, and the
   `packages.tsv`/`dependencies.tsv` rows.
3. **Publish** `daedalus-optim 0.1.0` to crates.io (ADR 0068:
   publish on version change).
4. **Re-point and deprecate**: kwavers' three call sites move to
   Daedalus (one import line each; the API is unchanged); leto-ops marks
   `application::optimization` deprecated; coeus-optim marks its
   `lbfgs` module deprecated; leto #494 is re-filed against Daedalus
   (daedalus #5; answered by slice 1's relative-curvature policy).
5. **Remove**: leto-ops deletes `application::optimization` in its next
   minor release; coeus-optim deletes `src/lbfgs/` likewise.
6. **Slice 2**: the objective contracts' remaining consumers, the
   `minimize` family, and `least_squares` migrate from coeus-optim to
   Daedalus (the Coeus LM issues #749 and #786–#790 travel with that
   code); the atlas "Nonlinear model fitting" row is updated to name
   Daedalus for the solver and Coeus for the autodiff that feeds it.

## Consequences

- The Atlas gains an optimization owner, and the provider table's
  longest-standing open conflict (SOC/SSOT audit draft C10) is settled
  by construction rather than by picking a winner: both implementations
  survive, in the home whose charter describes what they are.
- kwavers' FWI keeps its externally-driven API bit-for-bit; no consumer
  of either implementation changes behaviour in the founding delivery.
- Coeus's crate shrinks to its actual charter — tensors, autodiff, NN
  orchestration, training-loop updates — and its objective-driven family
  stops being the stack's unowned second home for fitting code.
- leto-ops' SSOT sentence is retired; the leto README and the provider
  table finally agree, because both now describe the same settlement.
- Athena's boundary is sharpened, not moved: the solver/optimizer line
  in decision 2 is the first place the Atlas states it as a rule, and
  it protects Athena from optimizer accretion exactly as much as it
  protects Daedalus from solver accretion.
- A new repository is a real cost — one more pin, one more publish
  pipeline, one more conformance surface. It is paid once, against a
  conflict that had already produced two divergent implementations of
  the same algorithm and would have produced a third.
