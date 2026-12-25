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

Kleio, formerly OxiDB, holds two engines. The legacy one is a broad prototype
whose transactions and formats are not qualified. The transactional profile,
`Connection::open_transactional`, is a small one with a single authoritative
write-ahead log.

## Decision

Register Kleio as a domain provider, and admit its transactional profile
only. The admission covers one integer primary key with integer and text
columns, inserts, updates and deletes by primary key, explicit and implicit
transactions, one exclusive writer, and reopening after a crash (including
removal of an unfinished trailing WAL append via Kleio #132 and
`Connection::removed_log_bytes()`). Kleio's
[profile document](https://github.com/ryancinsight/kleio/blob/main/docs/transactional-profile-v1.md)
states the limits.

Outside the admission:

- `Connection::open`, `open_in_memory` and every other legacy constructor
- The decimal and indexed profiles, vector search, graphs and retrieval
- PostgreSQL or MariaDB compatibility
- Production, clinical or patient data
- Publication to crates.io

No member may depend on Kleio's legacy surface. Widening the admission needs
an amendment with its own evidence.

## The new-construction gate

| ADR 0056 condition | Evidence |
| --- | --- |
| 1. Unowned, stated context | Kleio owns schema, constraints, queries, transactions and recovery of keyed records. Consus keeps scientific formats and compression, Moirai scheduling and hashing, Mnemosyne allocation. Kleio sits beside Consus in the domain layer |
| 2. Named driver | The registered-workspace catalog: it appends dataset revisions, refuses stale ones and must survive a crash |
| 3. First consumer | [The Atlas reference](../../verification/kleio-reference/README.md), on synthetic identifiers, including stale-revision rejection and torn-append reopen in `tests/synthetic_catalog.rs`. RITK keeps asset formats, revision checks and geometry |
| 4. Complete vertical slice | The profile parses, checks, logs, commits, recovers and reads back real rows |
| 5. Independent oracle | SQLite, run on the same histories statement by statement. A database has no closed form, and SQLite shares no code with Kleio |
| 6. Inward, acyclic direction | `check_graph.py` resolves the recorded commit through Cargo. Kleio takes its checksum from Consus and its hash from Moirai, and brings no async runtime, HTTP client or server into an embedding |
| 7. One delivery | The gitlink, catalog, naming, roadmap, records and verification move together |

Condition 4 also asks for generic scalars and typed quantities. The profile
stores integers and text and computes nothing physical, so neither applies.

## Consequences

- Atlas gains a relational owner. Members that need keyed, transactional
  records use it instead of adding their own store.
- The conformance baseline records Kleio's inherited debt at admission, with
  all 20 previously detected production scattered-container sites resolved
  prior to pin refresh (`scattered_containers: 0`). The ratchet only lets
  counts fall.
- The legacy engine, concurrent readers, indexed/decimal profiles, broader SQL,
  and dependency consolidation remain outside this initial admission. Kleio
  [#64](https://github.com/ryancinsight/kleio/issues/64),
  [#65](https://github.com/ryancinsight/kleio/issues/65), and
  [#94](https://github.com/ryancinsight/kleio/issues/94) remain open and gate
  unrestricted admission and subsequent phases.
- The profile keeps its whole log and rebuilds its index on every open, so
  opening slows as history grows. Kleio
  [#124](https://github.com/ryancinsight/kleio/issues/124) covers its
  per-row synchronization in explicit transactions.
