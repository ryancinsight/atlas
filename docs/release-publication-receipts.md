# Reviewed publication receipts (Atlas #1012)

A registry entry is not qualification. A receipt identifies a previously
qualified, successfully published exact crate and version. It does not authorize
a new publication, change a release scope, or weaken a required provider,
hardware, SemVer, or independent-review gate.

The provider has two separate operations:

1. **Admission proposal:** atlas_release_admission.admit_from_github reads
   one exact official workflow attempt and its complete required job inventory.
   It requires the successful receipt-producing step, its exact package marker,
   and matching qualifying/publishing toolchain identities. Its result is a
   proposal, not an independently verified registry archive or committed ledger.
2. **Reuse verification:** the uncalled verify-publication-receipt action
   accepts only a committed repository-relative ledger. The qualification
   policy is selected by the independently pinned Atlas provider's immutable
   historical inventory, keyed by exact repository, source SHA and workflow
   path, not by a policy in the candidate checkout. It revalidates the exact
   official job/log evidence before packaging or registry checks. It compares the resulting
   receipt with the committed ledger record, never trusting its digest alone.
   Then it requires a clean exact private checkout, source ancestor relation,
   fresh external target/build directories, exact toolchain, a Cargo-generated
   locked standalone package, official unyanked sparse checksum and owner,
   bounded archive validation (two mandatory zero tar end blocks, strict zero
   remainder, gzip footer completion and strict registry JSON) and byte-identical package-file payloads other
   than the changed VCS commit record. Every ordinary package file, including
   the original manifest and inherited readme/license, matches a regular
   historical Git blob at both the publication source and current revision.
   Generated normalized manifest and lock are compared to the independently
   generated current package, including their standalone registry graph.

The ledger is schema 1, with exactly schema and receipts fields. Each receipt
has the exact fields of atlas_release_receipt.Receipt. The provider-owned
historical policy inventory is deliberately empty until independently reviewed
entries are approved and published at an immutable Atlas pin. A policy must
bind the historical workflow and all actual jobs, including SemVer and every
other applicable qualification. Every job must succeed unless its exact name
is explicitly approved to be skipped for that same historical source and
event set. Unexpected, missing, duplicate, failed or unapproved skipped jobs
cannot admit a receipt. No caller or candidate can redefine the gate list.
A caller must provide ordinary read-only GitHub access for exact official
attempt evidence and retain sufficient exact Git history.
A missing or unavailable official log, mismatched evidence digest, incomplete
history, or ambiguous source must stop reuse. If logs expire, a separately
reviewed durable attestation mechanism is needed; there is no checksum-only
fallback. Raw logs and credentials are not written to the ledger.

Source qualification is not production qualification. This provider proposal has
no ledger insertion, publishing, receipt reuse in an existing workflow, or
consumer activation. Exact hosted/native tests and independently verified real
archive evidence are prerequisites to any admission, and the current release
workflow/toolchain receipt log integration requires its own review.

The isolated native qualification job runs all six actual Git/Cargo fixtures on
Linux, macOS and Windows. It provisions only the pinned Rust 1.97.0 toolchain
before the fixture. Each fixture creates its own dependency-free workspace,
private Cargo home, external target and intermediate directories, and enforces
offline Cargo. The registry and admission evidence in those fixtures is
synthetic; the Git checkout, archive generation, normalization and inherited
workspace README are real. A missing, skipped or failed test or matrix result
fails the aggregate. The isolated real fixture file is outside the existing
ordinary pytest testpaths, so the general fast/slow partitions do not repeat
the dedicated native Cargo work. The shared process-tree runner caps the entire
fixture process at 300 seconds with its existing retirement budget; the job
leaves the remaining time for setup. There are no member checkouts or
publication actions.
