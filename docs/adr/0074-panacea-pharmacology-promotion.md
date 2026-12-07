# ADR 0074: Register Panacea for pharmacology evidence and analytical PK

- Status: Accepted
- Date: 2026-12-03
- Class: `[arch]`
- Relates to: [ADR 0028](0028-asclepius-biological-response-promotion.md),
  [ADR 0056](0056-new-construction-promotion-path.md), and
  [ADR 0058](0058-prometheus-phase-0-charter.md)

## Decision

Register Panacea as a scientific-domain provider. The initial integration
candidate is the 0.5.0 source revision; registration requires qualification
of the exact gitlink and independent review. The first Atlas consumer is the
[Atlas pharmacology reference analysis](../../verification/panacea-reference/README.md).
It imports and replays an attributed ChEMBL binding observation to verify
source attribution and units, then evaluates an independent analytical tracer
for exposure and mass balance. The consumer uses `ChemblEvidence`,
`ChemblSources`, and `OneCompartment` from the pinned provider.

The delivery verifies the evidence path before downstream pharmacokinetic
development can depend on it. The binding observation supplies no parameters
to the abstract tracer. The analysis covers only the independent reference
cases.

## Ownership and qualification

Panacea owns chemical and target identity in pharmacology evidence, assay
qualification, and domain-specific PK. The ownership table assigns biological
response laws to Asclepius and generic species balances and reaction networks
to Prometheus. Aequitas supplies physical quantities and Eunomia supplies
native scalar arithmetic. Consus retains ownership of general persistence.

The reference analysis calls the real methods with both native precisions.
It checks the source's 18,100 nM concentration using its SI conversion.
The independent tracer has a unit-time half-life. At two half-lives one quarter
remains, three quarters are eliminated, and concentration equals remaining
amount divided by the typed volume. The dependency check resolves the actual
pinned graph through Cargo, verifies the checkout against the gitlink, and
requires both consumer and provider to use the same registry Aequitas and
Eunomia. Panacea's direct libm edge must resolve to the package Eunomia
already uses, so it only selects features. Cargo rejects runtime dependency
cycles.

Embedding this slice in Asclepius would couple response laws to assay ingestion.
Prometheus could supply generic network laws to later compartment work
without taking ownership of pharmacology semantics. Keeping the reference
analysis as a standalone consumer lets Atlas verify the existing implementations
through their public interfaces.

Registration was authorized on 2026-12-07. Landing still requires independent
review and exact integration checks. Crate publication and qualification of
additional compartment models are separate.
