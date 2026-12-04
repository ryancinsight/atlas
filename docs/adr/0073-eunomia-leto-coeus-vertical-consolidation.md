# ADR 0073: Eunomia–Leto–Coeus vertical consolidation record (restored)

- Status: Proposed
- Date: 2026-12-01
- Item: [ATLAS-ADR0069-STAGES](../../backlog/atlas-adr0069-stages.md)
- Basis: 2b000c51b

## Context

`atlas:0069` is taken by locked-source SemVer doctrine and must not be
overwritten. The vertical-redundancy Proposed record exists only on
`origin/docs/adr-0069-restore`. PARITY-1 through PARITY-9 (topk_axis,
cross_into, triangular, embedding_gather, ray_line_integrals, SincOp,
triangular fast path, J0/J1, K0, 22 UnaryOps) closed 2026-10-08 with
merge SHAs in leto and hephaestus history. This record re-homes that
decision under the next free number.

## Decision

One scalar surface (eunomia), one slice-kernel surface (leto-ops), one
sparse vocabulary (leto): one validation site per op. Coeus and eunomia
commits citing the old number are historical references, not renames.

Companion narrow edit (no second ADR): `cfd-python` GIL scope.
`Python::detach` already wraps `bifurcation.rs:124` and
`poiseuille_2d.rs:250`; `solver_2d/`, `solver_3d/`, `womersley.rs` carry
none (verified by `detach` search: 2 hits). Port each remaining
input-sensitive `solve`: copy Python-owned config/geometry to Rust
values before detach, run the solver with no interpreter contact inside,
keep NumPy conversion under the GIL, map errors to `PyErr`.

## Rejected alternatives

- Reusing 0069: collides with the live SemVer record.
- Renumbering coeus/eunomia history: rewrites landed commits.
- Detaching NumPy construction too: `PyArray2` creation needs the GIL.

## Consequences

Landing this record under 0073 closes the stale-basis on the stages
item. The GIL port is proven by a barrier/event-synchronized
Python-thread overlap test plus value-semantic result checks, replacing
the PR #365 bounded-wait test.

## Validation

Exit checks: stages item cites this ADR number; no `docs/adr/0069*`
file is modified; `detach` search covers every `solver_2d|3d|womersley`
site. Overturning evidence: a consumer needing a second scalar or
slice-kernel vocabulary, or a solver that must hold the GIL while
computing.
