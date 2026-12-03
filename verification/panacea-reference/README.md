# Atlas pharmacology reference analysis

The Atlas analysis verifies the pinned Panacea evidence and PK APIs with
Aequitas quantities and Eunomia scalars. It uses the attributed provider
fixture in the gitlink and a separate abstract tracer with two half-life
intervals. See [ADR 0073](../../docs/adr/0073-panacea-pharmacology-promotion.md).

Run from an Atlas checkout with Rust 1.95.0 and Python 3.11 or newer.
Cargo runs from a fresh temporary directory to exclude Atlas development
source overrides.

```bash
set -o pipefail
atlas_root=$(pwd)
git submodule update --init repos/panacea
cd "$(mktemp -d)"
manifest="$atlas_root/verification/panacea-reference/Cargo.toml"
cargo +1.95.0 test --locked --manifest-path "$manifest"
cargo +1.95.0 metadata --locked --format-version 1 --manifest-path "$manifest" |
  python3 "$atlas_root/verification/panacea-reference/check_graph.py"
```
