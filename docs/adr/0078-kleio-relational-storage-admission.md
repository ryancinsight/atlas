# ADR 0078: Admit Kleio's transactional profile for relational storage

- Status: Accepted
- Date: 2026-12-24
- Class: `[arch]`
- Relates to: [ADR 0056](0056-new-construction-promotion-path.md) and
  [ADR 0074](0074-panacea-pharmacology-promotion.md)

## Context

No Atlas member stores keyed records under transactions. Consus owns
scientific file formats: it writes arrays and archives, and has no
constraints, no multi-row commit and no crash recovery of partial updates.
Applications that register revisions of datasets need those three.

Kleio, formerly OxiDB, can be opened in two ways. Its legacy constructors
reach a broad prototype whose transactions and formats are not qualified. The
transactional profile, `Connection::open_transactional`, runs the same
executor and key-value store under stricter rules: one authoritative
write-ahead log, an exclusive lock on its directory, and a short list of
statements, checked before they run.

## Decision

Register Kleio as a domain provider, and admit its transactional profile
only. The admission covers:

- One integer primary key with integer and text columns
- Inserts, updates and deletes by primary key, in explicit and implicit
  transactions
- One connection at a time. While it is open, every other one is refused,
  even to read
- Reopening after the process dies, also in the middle of an append to the log.
  `Connection::removed_log_bytes` then reports the size of the unfinished record
  that opening removed

Kleio's [profile document](https://github.com/ryancinsight/kleio/blob/c8d0398fe35dec97f17e4dcff6f79959b53639a4/docs/transactional-profile-v1.md)
at the pinned commit states the limits. Two of them matter most. Nothing
beyond the file sync contract is claimed for a power failure. SQL text cannot
yet hold a negative number or an apostrophe inside a string; both work as
bound parameters (Kleio [#133](https://github.com/ryancinsight/kleio/issues/133)).

Outside the admission:

- `Connection::open`, `open_in_memory` and every other legacy constructor
- The decimal and indexed profiles, vector search, graphs and retrieval
- PostgreSQL or MariaDB compatibility
- Production, clinical or patient data
- Publication to crates.io

A member that depends on Kleio may use the profile alone. No check enforces
this yet, because no member depends on Kleio; the first one brings that check
with it. Widening the admission needs an amendment with its own evidence.

## The new-construction gate

| ADR 0056 condition | Evidence |
| --- | --- |
| 1. Unowned, stated context | Kleio owns schema, constraints, queries, transactions and recovery of keyed records. Consus keeps scientific formats and compression, Moirai scheduling and hashing, Mnemosyne allocation. Kleio sits beside Consus in the domain layer |
| 2. Named driver | An offline registered-workspace catalog, proposed in Kleio's [transition plan](https://github.com/ryancinsight/kleio/blob/c8d0398fe35dec97f17e4dcff6f79959b53639a4/docs/kleio-transition.md). It appends dataset revisions, refuses stale ones and must survive a crash. The catalog itself decides what is stale; Kleio undoes the refused revision. The reference's `tests/synthetic_catalog.rs` and Kleio's own [catalog test](https://github.com/ryancinsight/kleio/blob/c8d0398fe35dec97f17e4dcff6f79959b53639a4/tests/opensdt_synthetic_catalog.rs) exercise that contract on synthetic records. No Atlas member depends on it yet |
| 3. First consumer | [The Atlas reference](../../verification/kleio-reference/README.md), on synthetic identifiers. RITK keeps asset formats, revision checks and geometry |
| 4. Complete vertical slice | The profile parses, checks, logs, commits, recovers and reads back real rows |
| 5. Analytical oracle | A keyed table is a finite map, so a small model predicts the status and the rows of every statement. `check_histories.py` compares Kleio with that model. SQLite must agree as well, as a second and differential check |
| 6. Inward, acyclic direction | `check_graph.py` resolves the recorded commit through Cargo. Kleio takes its checksum from Consus and its hash from Moirai, and a list of allowed dependencies keeps async runtimes, HTTP clients and servers out |
| 7. One delivery | The gitlink, catalog, naming, roadmap, records and verification move together |

Condition 4 also asks for generic scalars and typed quantities. The profile
stores integers and text and computes nothing physical, so neither applies.

## What this overrides

**Kleio's own order.** Kleio
[#94](https://github.com/ryancinsight/kleio/issues/94) allows no Atlas
admission until #64, #65 and the ADR 0056 gates pass. Both issues are open:

- [#64](https://github.com/ryancinsight/kleio/issues/64) stays open because
  an exclusive lock still prevents concurrent readers. It names the legacy
  engine, but the admitted profile has the same limit.
- [#65](https://github.com/ryancinsight/kleio/issues/65) asks to qualify the
  legacy workspace before Atlas admission. The failures it lists are gone and
  the workspace tests pass on three platforms, but nobody has recorded it as
  qualified.

This record admits the profile first and leaves the legacy engine out. The
three issues stay open and still gate any wider admission.

**The member freeze.** The [v1 roadmap](../coordination/v1-release/roadmap.md)
froze the set at 30 members for 1.0 on 2026-12-13. Kleio makes it 31, and
decision 12 there is open until the freeze is confirmed or moved.

## Consequences

- Atlas gains a relational owner. Members that need keyed, transactional
  records use it instead of adding their own store.
- The conformance baseline records Kleio's inherited debt at admission. The
  ratchet only lets it fall. Of its 20 scattered containers, 16 were removed
  first. The other four were respelled in a form that the scan does not count
  (Kleio [#136](https://github.com/ryancinsight/kleio/issues/136)).
- The legacy engine stays in the repository, unqualified.
- The profile keeps its whole log and rebuilds its index on every open, so
  opening slows as history grows. Kleio
  [#124](https://github.com/ryancinsight/kleio/issues/124) covers its
  per-row synchronization in explicit transactions.
