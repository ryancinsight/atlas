"""Check the resolved production boundary of Atlas's Kleio consumer.

Reads `cargo metadata` for one platform, because Cargo records every target's
dependencies otherwise and a browser-only one names Tokio.
"""

import json
from pathlib import Path
import subprocess
import sys

REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"
# What Kleio itself may depend on. Embedding the engine must not bring an async
# runtime, an HTTP client or a server, so a new dependency needs a decision here.
DIRECT = {
    "async-trait",
    "consus-compression",
    # Atlas's SIMD member, for the vector similarity dot product. Compute only:
    # it brings no runtime, client or server.
    "hermes-simd",
    "moirai-crypto",
    "rand",
    "serde",
    "serde_json",
    "serde_with",
    "tempfile",
    "toml",
    "uuid",
}
# In a browser, Kleio also needs these two.
BROWSER = {"getrandom", "wasm-bindgen"}
# The same promise for what those dependencies bring in turn.
FORBIDDEN = {"tokio", "async-std", "async-executor", "smol", "hyper", "openssl-sys"}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


metadata = json.load(sys.stdin)
root = Path(__file__).resolve().parents[2]
checkout = root / "repos/kleio"


def git(*arguments: str, cwd: Path) -> str:
    return subprocess.check_output(["git", *arguments], cwd=cwd, text=True).strip()


require(
    git("rev-parse", "HEAD", cwd=checkout) == git("rev-parse", ":repos/kleio", cwd=root),
    "Kleio checkout does not match the Atlas gitlink",
)

packages = {package["id"]: package for package in metadata["packages"]}
nodes = {node["id"]: node for node in metadata["resolve"]["nodes"]}


def runtime(package: str) -> set[str]:
    """Normal dependencies; development and build ones stay out."""
    return {
        edge["pkg"]
        for edge in nodes[package]["deps"]
        if any(kind["kind"] is None for kind in edge["dep_kinds"])
    }


(kleio,) = (
    package for package in runtime(metadata["resolve"]["root"]) if packages[package]["name"] == "kleio-db"
)
require(
    Path(packages[kleio]["manifest_path"]).resolve().is_relative_to(checkout),
    "Atlas must resolve kleio-db from the recorded checkout",
)

closure, pending = set(), [kleio]
while pending:
    package = pending.pop()
    if package not in closure:
        closure.add(package)
        pending.extend(runtime(package))
found = FORBIDDEN & {packages[package]["name"] for package in closure}
require(not found, f"Kleio brings {', '.join(sorted(found))} into an embedding")

# Kleio takes its checksum and hash from the owning Atlas members.
direct = {packages[package]["name"] for package in runtime(kleio)}
for name in ("consus-compression", "moirai-crypto"):
    require(name in direct, f"Kleio must take {name} from its owner")
# The manifest names the dependencies of every platform, and the optional ones.
declared = {entry["name"] for entry in packages[kleio]["dependencies"] if entry["kind"] is None}
gained = (direct | declared) - DIRECT - BROWSER
require(not gained, f"Kleio gained {', '.join(sorted(gained))}")
for package in closure - {kleio}:
    require(packages[package]["source"] == REGISTRY, f"{package} must come from crates.io")
print("the Kleio dependency boundary holds")
