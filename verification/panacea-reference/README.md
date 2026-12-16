# Atlas pharmacology reference analysis

The Atlas analysis verifies the pinned Panacea evidence and PK APIs with
Aequitas quantities and Eunomia scalars. It uses the attributed provider
fixture in the gitlink and a separate abstract tracer with two half-life
intervals. A separate two-compartment scenario uses the shared Horae
stepper to verify internal redistribution, external loss, and the typed end
instant in both native precisions. The brain exposure scenario starts with
equal plasma and brain unbound concentrations and compares the amount
transfer with and without a fixed competitor. It verifies brain retention,
conservation, and both typed concentration-time integrals. The metabolite
scenario follows one fraction of parent removal into a metabolite with its
own elimination and unbound exposure. It resumes from the first accepted
state with a fresh Horae workspace, then verifies the same molar balance
and the cumulative plasma and metabolite exposure increments. The PBPK
qualification test also replays both barrier directions through RK4 against the
independently generated comparison table committed in Panacea. The graph
check verifies that the consumer and Panacea resolve the same registry Horae
package. See [ADR 0074](../../docs/adr/0074-panacea-pharmacology-promotion.md).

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
