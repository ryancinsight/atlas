"""Check the resolved production boundary of Atlas's Panacea consumer."""

import json
from pathlib import Path
import subprocess
import sys


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


metadata = json.load(sys.stdin)
root = Path(__file__).resolve().parents[2]
checkout = root / "repos/panacea"
pin = subprocess.check_output(
    ["git", "rev-parse", ":repos/panacea"], cwd=root, text=True
).strip()
revision = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], cwd=checkout, text=True
).strip()
require(revision == pin, "Panacea checkout does not match the Atlas gitlink")

packages = {package["id"]: package for package in metadata["packages"]}
nodes = {node["id"]: node for node in metadata["resolve"]["nodes"]}
consumer = metadata["resolve"]["root"]


def runtime(package):
    dependencies = {}
    for edge in nodes[package]["deps"]:
        if any(kind["kind"] is None for kind in edge["dep_kinds"]):
            dependency = edge["pkg"]
            name = packages[dependency]["name"]
            existing = dependencies.setdefault(name, dependency)
            require(existing == dependency, f"Parallel {name} packages in {package}")
    return dependencies


direct = runtime(consumer)
panacea = direct["panacea-core"]
require(
    Path(packages[panacea]["manifest_path"]).resolve().is_relative_to(checkout),
    "Atlas must resolve panacea-core from the recorded checkout",
)
providers = runtime(panacea)
require(
    providers.keys()
    == {"aequitas", "eunomia", "horae-time", "libm", "serde", "serde_json", "typenum"},
    f"Unexpected Panacea runtime dependencies: {', '.join(sorted(providers))}",
)
# Panacea enables libm's `arch` feature for Eunomia's fused arithmetic.
# Both edges must resolve to the same package ID.
require(
    providers["libm"] == runtime(providers["eunomia"])["libm"],
    "Panacea and Eunomia must share one libm package",
)

# Cargo rejects production dependency cycles while resolving this graph.
# Requiring the same IDs also rejects parallel versions or sources of the
# providers at the consumer boundary.
for name in ("aequitas", "eunomia", "horae-time"):
    require(providers[name] == direct[name], f"Atlas and Panacea must share {name}")
    require(
        packages[direct[name]]["source"] == "registry+https://github.com/rust-lang/crates.io-index",
        f"Atlas must resolve {name} from crates.io",
    )
require(
    runtime(providers["aequitas"])["eunomia"] == providers["eunomia"],
    "Aequitas and Panacea must share Eunomia",
)
# Panacea 0.7.0-alpha.16 names type-level dimensions directly; they must be the
# same typenum package Aequitas encodes its quantities with.
require(
    runtime(providers["aequitas"])["typenum"] == providers["typenum"],
    "Aequitas and Panacea must share typenum",
)
