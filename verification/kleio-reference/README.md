# Atlas Kleio reference consumer

This consumer qualifies the one part of Kleio that Atlas admits: the
transactional profile, `Connection::open_transactional`, on synthetic data.
See [ADR 0078](../../docs/adr/0078-kleio-relational-storage-admission.md).

- `check_histories.py` runs seeded histories and compares every answer with a
  model, which predicts it from the definition of a keyed table, and with
  SQLite. The histories mix inserts, updates and deletes by primary key,
  explicit and implicit transactions, rejected duplicates, abandoned
  transactions and reopening.
- `tests/durability.rs` kills a writer process inside a transaction. Its
  commits must survive, its open transaction must not, and a second connection
  must be refused while the first lives. Power failure is not tested.
- `tests/synthetic_catalog.rs` exercises the catalog consumer boundary: it
  publishes revision B on top of A, then inserts a revision C that expects the
  stale parent A. The catalog code detects that and rolls back. After reopening,
  B is still current and C is absent. It then publishes C on top of B, and verifies recovery after a torn trailing WAL append.
- `check_graph.py` checks that Atlas builds the recorded Kleio commit, that
  Kleio's normal dependencies are on an allowed list for every platform, none of
  them an async runtime, HTTP client or server, and that it takes its checksum from Consus
  and its hash from Moirai.

Run from an Atlas checkout with Rust 1.97.0 and Python 3.11 or newer. Cargo
runs from a fresh directory to exclude the Atlas source overrides.

```bash
set -o pipefail
atlas_root=$(pwd)
git submodule update --init repos/kleio
reference="$atlas_root/verification/kleio-reference"
export CARGO_TARGET_DIR="$(mktemp -d)"
cd "$CARGO_TARGET_DIR"
cargo +1.97.0 test --locked --manifest-path "$reference/Cargo.toml"
cargo +1.97.0 build --locked --release --manifest-path "$reference/Cargo.toml"
python3 "$reference/check_histories.py" release/atlas-kleio-reference
host=$(rustc +1.97.0 -vV | sed -n 's/^host: //p')
cargo +1.97.0 metadata --locked --format-version 1 --filter-platform "$host" \
  --manifest-path "$reference/Cargo.toml" | python3 "$reference/check_graph.py"
```
