# ADR 0079: Nonlinear optimization ownership in Daedalus

- Status: Proposed
- Date: 2026-12-27
- Class: `[arch]`
- Relates to: [ADR 0056](0056-new-construction-promotion-path.md), [ADR 0062](0062-iterative-solver-and-preconditioner-ownership.md), and [ADR 0073](0073-eunomia-leto-coeus-vertical-consolidation.md).

## Context

The Atlas provider table assigns optimizers to Coeus. Leto nevertheless
describes its L-BFGS implementation as the simulation-stack single source of
truth, and both acoustic and elastic full-waveform inversion in Kwavers
consume its externally driven `LbfgsMemory`. Coeus has a scalar-generic
L-BFGS driver with strong-Wolfe search. The two algorithm homes conflict.
Optimization is a distinct responsibility, not an array or differentiation
operation.

## Decision

Daedalus is the proposed owner of objective-based nonlinear optimization:
optimizers, line searches, convergence, and termination contracts. The
registry package is `daedalus-optim`; the Rust library target is `daedalus`.

| Concern | Owner | Boundary |
| --- | --- | --- |
| Nonlinear objective optimization | Daedalus | Drives argmin/argmax from objective value or gradient, terminating on stationarity or an explicit nonconvergence condition. Includes L-BFGS and nonlinear least-squares fitting such as Gauss-Newton and Levenberg-Marquardt. |
| Posed equation solving | Athena | Solves Ax=b or F(x)=0 under a residual contract, including linear least squares (LSQR/LSMR). For objective-driven Jacobian-free Newton-Krylov, Daedalus owns the outer Newton/stationarity policy; Athena supplies the inner linear solve. General root finding is not transferred to Daedalus. |
| Automatic differentiation and NN training | Coeus | Supplies derivatives, tensor semantics, and training-side first-order update rules and state. It does not own general objective minimization. |
| Dense linear algebra | Leto | Supplies array and dense linear-algebra kernels independently of the optimizer's control policy. |
| Domain objectives | Consumer | Defines objective, constraints, physical state and acceptance in its domain; consumes rather than copies numerical optimizer machinery. |

The prior provisional use of the name Daedalus for parametric solid modelling
is superseded. No authoring implementation is being moved: if pursued, solid
modelling starts as a Gaia extension on its existing geometry foundation.

## First migration slice

The founding crate ports both L-BFGS contracts and their tests:
- Leto's f64 slice-level Armijo driver and externally driven `LbfgsMemory`.
- Coeus's f32/f64 whole-problem driver and strong-Wolfe search.

Preserve the storage, callback, numerical and termination contracts of each
entry point. Share an implementation rather than copy when contracts permit;
where policy or storage invariants differ, document and test the distinction.
Do not require a dependency from core Leto or Coeus back into a provider that
already depends on them, and keep the dependency graph acyclic.

## Migration and verification sequence

1. Register the exact qualified founding commit and review this proposal.
   This is a staged extraction under the consolidation path, not a claim that
   its deletion or consumer verification conditions are already satisfied.
2. With publication explicitly approved, release and verify the registry
   artifact, source receipt and fresh external consumer.
3. Migrate Kwavers acoustic and elastic FWI, including its math-crate
   exports and tests, to Daedalus. Replay analytical and differential FWI
   loss/gradient/step/termination tests and allocation/runtime comparisons.
4. Migrate any general nonlinear optimizer call sites discovered in Coeus,
   RITK, CFDrs or other consumers; no training-side first-order rule migration
   follows merely from its optimizer name.
5. Remove the respective superseded L-BFGS modules, exports, tests that
   have moved, duplicate documentation and obsolete versioned dependency
   declarations from Leto and Coeus after all identified consumers resolve
   against the published provider. Extend later slices to nonlinear
   least-squares algorithms using the same ownership and qualification rules.

This PR neither modifies the extraction-source repositories nor publishes a
crate. The migration ledger names the Leto
`crates/leto-ops/src/application/optimization` and Coeus
`crates/coeus-optim/src/lbfgs` source trees and the Kwavers
`kwavers-math` re-exports and acoustic/elastic FWI call sites. The deletion
ledger remains open until consumer migration and deletion evidence exist.

## Consequences

Proposed optimization ownership has one provider without a second dense
algebra, solver, autodiff or neural-network training implementation. Legacy
source remains temporarily in Leto and Coeus only until the explicitly staged
published migration is verified. No general optimization, production
qualification or full consolidation claim follows from the first slice.
