"""Check the resolved production boundary of Atlas's Panacea consumer."""

import json
from pathlib import Path
import subprocess
import sys

metadata = json.load(sys.stdin)
root = Path(__file__).resolve().parents[2]
checkout = root / "repos/panacea"
pin = subprocess.check_output(
    ["git", "rev-parse", ":repos/panacea"], cwd=root, text=True
).strip()
assert subprocess.check_output(
    ["git", "rev-parse", "HEAD"], cwd=checkout, text=True
).strip() == pin

packages = {package["id"]: package for package in metadata["packages"]}
nodes = {node["id"]: node for node in metadata["resolve"]["nodes"]}
consumer = metadata["resolve"]["root"]


def runtime(package):
    return {
        packages[edge["pkg"]]["name"]: edge["pkg"]
        for edge in nodes[package]["deps"]
        if any(kind["kind"] is None for kind in edge["dep_kinds"])
    }


direct = runtime(consumer)
panacea = direct["panacea-core"]
assert Path(packages[panacea]["manifest_path"]).resolve().is_relative_to(checkout)
providers = runtime(panacea)
assert providers.keys() == {"aequitas", "eunomia", "horae-time", "libm", "serde", "serde_json"}
# Panacea enables libm's `arch` feature for Eunomia's fused arithmetic.
# Both edges must resolve to the same package ID.
assert providers["libm"] == runtime(providers["eunomia"])["libm"]

# Cargo rejects production dependency cycles while resolving this graph.
# Requiring the same IDs also rejects parallel versions or sources of the
# providers at the consumer boundary.
for name in ("aequitas", "eunomia", "horae-time"):
    assert providers[name] == direct[name]
    assert packages[direct[name]]["source"] == "registry+https://github.com/rust-lang/crates.io-index"
assert runtime(providers["aequitas"])["eunomia"] == providers["eunomia"]
