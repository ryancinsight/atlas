"""Join installed-wheel runtime export censuses with the frozen reference inventories.

A census lists public names reachable by attribute traversal in one installed
release (see ``scripts/parity/census/probe.py``). The join reconciles that
independent denominator against the frozen documentation/golden inventories:

- ``present``: an inventory symbol resolves to a census row, directly or
  through a recorded module/class alias.
- ``foreign``: an inventory symbol at or under a re-exported module that the
  framework wheel does not ship (``tf.compat.v1.app.flags`` is absl). The
  census records such modules but never walks them.
- ``outside_rule``: an inventory symbol has an underscore component, which
  the census traversal never enumerates by rule.
- ``absent``: an inventory symbol under the framework root that resolves to no
  runtime row. These are documentation-only or renamed candidates.
- ``runtime_only``: canonical census rows that no inventory symbol resolves
  to, excluding foreign modules, module/class alias spellings and
  ``inherited`` members that only a foreign base (``tuple``, protobuf
  ``Message``) supplies. These are the extraction-gap candidates.

Neither side is admitted, removed or promoted by the join. A census never
establishes semantics, stability or Atlas parity.
"""

from __future__ import annotations

from collections import Counter
import hashlib
from pathlib import Path

from atlas_parity_schema import digest, fields, local_path, need, read_json

ROOTS = {"numpy": "numpy", "jax": "jax", "pytorch": "torch", "tensorflow": "tf"}
CANONICAL_KINDS = {"module", "class", "callable", "data", "member", "inherited"}
GAP_KINDS = CANONICAL_KINDS - {"inherited"}
ALL_KINDS = CANONICAL_KINDS | {"module-alias", "foreign-module"}
MAX_ALIAS_HOPS = 32


def decode(document: dict, context: str) -> tuple[dict[str, str], dict[str, str]]:
    """Expand the parent-grouped encoding into ``{path: kind}`` and aliases."""
    fields(document, {"kinds": list, "tree": dict, "aliases": list}, context)
    kinds = document["kinds"]
    need(set(kinds) <= ALL_KINDS and len(kinds) == len(set(kinds)), f"{context}: unknown census kind")
    rows: dict[str, str] = {}
    for parent, children in document["tree"].items():
        need(isinstance(children, list), f"{context}: malformed tree group {parent!r}")
        for child in children:
            need(isinstance(child, list) and len(child) == 2 and isinstance(child[0], str)
                 and type(child[1]) is int and 0 <= child[1] < len(kinds),
                 f"{context}: malformed row under {parent!r}")
            path = f"{parent}.{child[0]}" if parent else child[0]
            need(path not in rows, f"{context}: duplicate census row {path}")
            rows[path] = kinds[child[1]]
    aliases = {}
    for pair in document["aliases"]:
        need(isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair),
             f"{context}: malformed alias")
        need(pair[1] in rows and pair[0] not in aliases, f"{context}: dangling or duplicate alias {pair[0]}")
        aliases[pair[0]] = pair[1]
    return rows, aliases


def encode(rows: dict[str, str], aliases: dict[str, str]) -> dict:
    kinds = sorted(set(rows.values()))
    position = {kind: index for index, kind in enumerate(kinds)}
    tree: dict[str, list] = {}
    for path in sorted(rows):
        parent, _, name = path.rpartition(".")
        tree.setdefault(parent, []).append([name, position[rows[path]]])
    return {"kinds": kinds, "tree": tree, "aliases": sorted([a, t] for a, t in aliases.items())}


def resolve(symbol: str, rows: dict[str, str], aliases: dict[str, str]) -> str | None:
    """Rewrite the longest aliased prefix until the path is a canonical row."""
    path = symbol
    for _ in range(MAX_ALIAS_HOPS):
        if path in rows and rows[path] in CANONICAL_KINDS:
            return path
        parts = path.split(".")
        for cut in range(len(parts), 0, -1):
            prefix = ".".join(parts[:cut])
            if prefix in aliases:
                path = ".".join([aliases[prefix], *parts[cut:]])
                break
        else:
            return None
    return None


def under_foreign(symbol: str, rows: dict[str, str], aliases: dict[str, str]) -> bool:
    parts = symbol.split(".")
    for cut in range(len(parts), 0, -1):
        prefix = ".".join(parts[:cut])
        if prefix in aliases:
            return under_foreign(".".join([aliases[prefix], *parts[cut:]]), rows, {})
        if rows.get(prefix) == "foreign-module":
            return True
    return False


def join(framework: str, symbols: set[str], rows: dict[str, str], aliases: dict[str, str]) -> dict:
    root = ROOTS[framework]
    python = {s for s in symbols if s == root or s.startswith(root + ".")}
    covered: set[str] = set()
    present = outside = foreign = 0
    absent: list[str] = []
    for symbol in sorted(python):
        target = resolve(symbol, rows, aliases)
        if target is not None:
            covered.add(target)
            # A documented alias spelling also documents the object it names.
            covered.add(aliases.get(target, target))
            present += 1
        elif under_foreign(symbol, rows, aliases):
            foreign += 1
        elif any(part.startswith("_") for part in symbol.split(".")[1:]):
            outside += 1
        else:
            absent.append(symbol)
    runtime_only = sorted(p for p, kind in rows.items()
                          if kind in GAP_KINDS and p not in covered and p not in aliases)
    canonical = sum(kind in CANONICAL_KINDS for kind in rows.values())

    return {
        "inventory_symbols": len(symbols),
        "inventory_python_symbols": len(python),
        "inventory_non_python_symbols": len(symbols) - len(python),
        "census_rows": len(rows),
        "census_canonical_rows": canonical,
        "census_aliases": len(aliases),
        "present": present,
        "foreign": foreign,
        "outside_rule": outside,
        "absent": len(absent),
        "runtime_only": len(runtime_only),
        "covered_census_rows": len(covered),
        "runtime_only_by_kind": dict(sorted(Counter(rows[p] for p in runtime_only).items())),
        "absent_symbols": absent,
        "runtime_only_paths": runtime_only,
    }


def summary(result: dict) -> dict:
    return {key: value for key, value in result.items() if key not in {"absent_symbols", "runtime_only_paths"}}


def inventory_symbols(refs: dict) -> dict[str, set[str]]:
    by_framework: dict[str, set[str]] = {name: set() for name in ROOTS}
    for row in refs.values():
        by_framework.setdefault(row["framework"], set()).add(row["symbol"])
    return by_framework


def load_census(root: Path, row: dict, context: str) -> tuple[dict, dict[str, str], dict[str, str], Path]:
    path = local_path(root, row["path"])
    need(hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"], f"{context}: census hash drift")
    document = read_json(path)
    fields(document, {"schema_version": int, "framework": str, "configuration": str,
                      "reference_version": str, "probe": dict, "errors": list}, context)
    need(document["schema_version"] == 1, f"{context}: unsupported census schema")
    need(document["framework"] == row["framework"] and document["configuration"] == row["configuration"],
         f"{context}: census file names another framework or configuration")
    rows, aliases = decode(document, context)
    return document, rows, aliases, path


def absent_everywhere(root: Path, censuses: list[dict], symbols: dict[str, set[str]]) -> dict[str, dict[str, int]]:
    """Per framework, symbols no configuration reaches and those only a duplicate route reaches.

    Scope policy (Ryan, 2026-12-04): parity covers only unique components of
    TensorFlow, Keras or Torch. A non-default configuration such as
    TensorFlow's legacy ``tf_keras`` route re-provides Keras components, so a
    symbol absent from the default runtime but reached there is a duplicate,
    out of scope, and not an extraction gap.
    """
    default: dict[str, set[str]] = {}
    residual: dict[str, set[str]] = {}
    for row in censuses:
        _, rows, aliases, _ = load_census(root, row, f"{row['framework']}:{row['configuration']}")
        absent = set(join(row["framework"], symbols[row["framework"]], rows, aliases)["absent_symbols"])
        if row["configuration"] == "default":
            default[row["framework"]] = absent
        residual[row["framework"]] = residual.get(row["framework"], absent) & absent
    return {framework: {"absent": len(paths), "duplicate_route_only": len(default.get(framework, paths) - paths)}
            for framework, paths in sorted(residual.items())}


def validate_census(root: Path, relative: str | None, program: dict, refs: dict) -> tuple[dict, list[Path]]:
    """Recompute every census join and require the committed summaries to match."""
    if relative is None:
        return {}, []
    index_path = local_path(root, relative)
    index = read_json(index_path)
    fields(index, {"schema_version": int, "censuses": list, "public_surface_complete": bool,
                   "semantics_evidence": bool, "scope_residual": dict}, "runtime census")
    need(index["schema_version"] == 1, "unsupported runtime census index")
    need(index["public_surface_complete"] is False and index["semantics_evidence"] is False,
         "a runtime census cannot close a public surface or assert semantics")
    snapshots = {row["framework"]: row for row in program["reference_snapshots"]}
    symbols = inventory_symbols(refs)
    inputs, report, seen = [index_path], {}, set()
    for row in index["censuses"]:
        fields(row, {"framework": str, "configuration": str, "path": str, "sha256": str,
                     "summary": dict}, "runtime census row")
        framework, configuration = row["framework"], row["configuration"]
        context = f"{framework}:{configuration} runtime census"
        need(framework in snapshots and (framework, configuration) not in seen,
             f"{context}: unknown or duplicate census")
        seen.add((framework, configuration))
        digest(row["sha256"], context)
        document, rows, aliases, path = load_census(root, row, context)
        need(document["reference_version"] == snapshots[framework]["version"],
             f"{context}: census release differs from the frozen inventory")
        versions = {name: meta.get("version") for name, meta in document["probe"].get("distributions", {}).items()}
        need(versions.get(document["probe"].get("primary_distribution")) == snapshots[framework]["version"],
             f"{context}: installed primary distribution is not the frozen release")
        result = summary(join(framework, symbols[framework], rows, aliases))
        result["probe_errors"] = len(document["errors"])
        need(result == row["summary"], f"{context}: committed join summary drift")
        report[f"{framework}:{configuration}"] = {key: result[key] for key in (
            "inventory_python_symbols", "census_canonical_rows", "present", "foreign", "outside_rule",
            "absent", "runtime_only", "probe_errors")}
        inputs.append(path)
    need({(name, "default") for name in snapshots} <= seen,
         "runtime census must cover the default configuration of all four frozen frameworks")
    residual = absent_everywhere(root, index["censuses"], symbols)
    need(residual == index["scope_residual"], "committed cross-configuration residual drift")
    report["scope_residual"] = residual
    return report, inputs


def main(argv: list[str] | None = None) -> int:
    """List one framework's absent inventory symbols or runtime-only census paths."""
    import argparse
    import sys

    from atlas_parity import DEFAULT, _read_program
    from atlas_parity_references import references

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("framework", choices=sorted(ROOTS))
    parser.add_argument("--configuration", default="default",
                        help="runtime configuration, or 'every' for absences in all of them")
    parser.add_argument("list", choices=("absent", "runtime-only"))
    parser.add_argument("--prefix", default="", help="only paths starting with this prefix")
    parser.add_argument("--root", type=Path, default=DEFAULT)
    args = parser.parse_args(argv)
    try:
        program = _read_program(args.root)
        index = read_json(local_path(args.root, program["files"]["runtime_census"]))
        chosen = [r for r in index["censuses"] if r["framework"] == args.framework and
                  args.configuration in ("every", r["configuration"])]
        if not chosen or (args.configuration == "every" and args.list != "absent"):
            parser.error("unknown configuration, or 'every' with runtime-only")
        refs, _ = references(args.root, program["reference_snapshots"])
        symbols = inventory_symbols(refs)[args.framework]
        results = []
        for row in chosen:
            _, rows, aliases, _ = load_census(args.root, row, f"{args.framework}:{row['configuration']}")
            results.append(join(args.framework, symbols, rows, aliases))
        result = results[0]
        for other in results[1:]:
            result["absent_symbols"] = sorted(set(result["absent_symbols"]) & set(other["absent_symbols"]))
    except (ValueError, OSError, KeyError) as error:
        print(f"atlas-parity-census: {error!r}", file=sys.stderr)
        return 2
    key = "absent_symbols" if args.list == "absent" else "runtime_only_paths"
    try:
        for path in result[key]:
            if path.startswith(args.prefix):
                print(path if args.list == "absent" else f"{path}\t{rows[path]}")
    except BrokenPipeError:
        sys.stderr.close()
    return 0
