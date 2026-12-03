#!/usr/bin/env python3
"""Compute the dependency-ordered crates.io publish sequence for the Atlas stack.

crates.io rewrites a ``{ version, git }`` dependency to a registry dependency when
packaging, so a git source is not itself a publishing blocker — the dependency
simply has to exist on crates.io already. Verified 2026-07-28 by packaging
``aequitas``, which fails with::

    no matching package named `eunomia` found
    location searched: crates.io index

That makes publish order the real constraint: a crate is publishable only once
every first-party crate it depends on is published. This script derives that
order from the manifests rather than from a hand-maintained list, which would
drift on the first new crate.

Reads every ``Cargo.toml`` under ``repos/`` (excluding directories absent from
``.gitmodules``), builds the first-party dependency graph over publishable
packages, and emits a topological order. Normal and build dependencies constrain
the order; dev-dependencies are reported separately because they do not need to
be on the registry for ``cargo publish --no-verify`` and they routinely form
legal cycles.

Exit status is 0 when a required order exists, 1 on a required cycle or name
collision, and 2 on a usage error or incomplete committed manifest input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from collections import defaultdict
from collections.abc import Iterator
from itertools import groupby
from operator import itemgetter
from pathlib import Path

from atlas_git_process import clean_process_env
from lockfile import GitUnavailable, read_blobs, run_git

# Directories under repos/ that are not part of the recorded stack. Anything not
# in .gitmodules is local work (README "Revision contract"); the private
# consumer is additionally never named in stack artifacts.
DEP_SECTIONS_ORDERING = ("dependencies", "build-dependencies")
DEP_SECTIONS_REPORTED = ("dev-dependencies",)


def _packages_from_gitmodules(text: str) -> set[str]:
    """Return recorded member directory names from gitmodules text."""
    return {Path(m).name for m in re.findall(r"^\s*path\s*=\s*(.+?)\s*$", text, re.M)}


def recorded_packages(root: Path) -> set[str]:
    """Return the submodule directory names recorded in .gitmodules."""
    gitmodules = root / ".gitmodules"
    if not gitmodules.is_file():
        raise SystemExit(f"{gitmodules} not found; run from the Atlas root")
    return _packages_from_gitmodules(gitmodules.read_text(encoding="utf-8"))


def iter_manifests(root: Path, packages: set[str]):
    """Yield (repo_name, manifest_path) for every Cargo.toml in a recorded package."""
    for repo in sorted(packages):
        repo_dir = root / "repos" / repo
        if not repo_dir.is_dir():
            continue
        for manifest in repo_dir.rglob("Cargo.toml"):
            parts = set(manifest.parts)
            if "target" in parts or "worktrees" in parts:
                continue
            yield repo, manifest


def exact_manifest_entries(
    root: Path, skipped: list[tuple[str, str]]
) -> Iterator[tuple[str, Path, bytes]]:
    """Read manifests from the provider commits recorded by Atlas.

    The normal worktree scan is useful during development but can attribute
    uncommitted provider edits to a release graph. This source reads each
    provider's committed gitlink object instead, so dirty nested worktrees are
    excluded from the result.
    """
    env = clean_process_env()
    head = run_git(("rev-parse", "--verify", "HEAD"), root, env=env).strip().decode("ascii")
    gitmodules = run_git(("show", f"{head}:.gitmodules"), root, env=env)
    packages = _packages_from_gitmodules(gitmodules.decode("utf-8"))
    gitlinks = {}
    listing = run_git(("ls-tree", "-z", head, "--", "repos/"), root, env=env)
    for record in listing.split(b"\0"):
        if record:
            header, path = record.split(b"\t", 1)
            mode, _, oid = header.split()
            if mode == b"160000":
                gitlinks[os.fsdecode(path.removeprefix(b"repos/"))] = oid.decode("ascii")

    for repo in sorted(packages):
        provider = root / "repos" / repo
        revision = gitlinks.get(repo)
        if revision is None:
            skipped.append((f"repos/{repo}", "no committed gitlink"))
            continue
        try:
            listing = run_git(("ls-tree", "-r", "-z", revision), provider, env=env)
            manifests = {}
            for record in listing.split(b"\0"):
                header, _, path = record.partition(b"\t")
                parts = path.split(b"/")
                if parts[-1] != b"Cargo.toml" or b"target" in parts or b"worktrees" in parts:
                    continue
                mode, kind, oid = header.split()
                if kind != b"blob" or mode == b"120000":
                    raise GitUnavailable(f"{os.fsdecode(path)}: expected a regular manifest")
                manifests[os.fsdecode(path)] = oid.decode("ascii")
            del listing
            blobs = read_blobs(provider, list(dict.fromkeys(manifests.values())), env=env)
        except GitUnavailable as exc:
            skipped.append((f"repos/{repo}", f"{revision}: {exc}"))
            continue
        for path, oid in manifests.items():
            yield repo, provider / path, blobs[oid]
        del blobs


def workspace_dependency_table(table: dict) -> dict:
    """Return a manifest's `[workspace.dependencies]`, or an empty table."""
    workspace = table.get("workspace")
    if not isinstance(workspace, dict):
        return {}
    inherited = workspace.get("dependencies")
    return inherited if isinstance(inherited, dict) else {}


def dependency_names(
    table: dict,
    sections: tuple[str, ...],
    inherited: dict | None = None,
    *,
    skip_optional: bool = False,
) -> set[str]:
    """Collect dependency names from the given sections, including target-specific ones.

    Two indirections separate a dependency table key from the registry name
    the publish order needs, and missing either drops an edge silently — a
    dropped edge produces a plausible earlier wave rather than an error.

    The first is `package = "x"`, which renames the crate at the use site. The
    second is `dep.workspace = true`, which inherits the whole specification —
    *including* that rename — from the workspace root, leaving the member
    manifest showing only the bare key. `ares` is the witness: its member
    manifest says `proteus.workspace = true` while the root says
    `proteus = { package = "proteus-mat", ... }`, so reading the member alone
    yields `proteus`, matches no package, and drops the edge to `proteus-mat`
    that must publish first.
    """
    names: set[str] = set()
    inherited = inherited or {}

    def registry_name(name: str, spec: object) -> str:
        if isinstance(spec, dict):
            if "package" in spec:
                return spec["package"]
            if spec.get("workspace") is True:
                root_spec = inherited.get(name)
                if isinstance(root_spec, dict) and "package" in root_spec:
                    return root_spec["package"]
        return name

    def harvest(container: dict) -> None:
        for section in sections:
            for name, spec in (container.get(section) or {}).items():
                if skip_optional and isinstance(spec, dict) and spec.get("optional") is True:
                    continue
                names.add(registry_name(name, spec))

    harvest(table)
    for cfg in (table.get("target") or {}).values():
        if isinstance(cfg, dict):
            harvest(cfg)
    return names


def rel(path: Path, root: Path) -> str:
    return str(path.relative_to(root)).replace("\\", "/")


def load_graph(root: Path, *, exact_gitlinks: bool = False):
    """Return package metadata, dependency graphs, and manifest diagnostics."""
    packages: dict[str, dict] = {}
    order_edges: dict[str, set[str]] = {}
    required_edges: dict[str, set[str]] = {}
    dev_edges: dict[str, set[str]] = {}
    skipped: list[tuple[str, str]] = []
    collisions: dict[str, list[dict]] = defaultdict(list)

    if exact_gitlinks:
        source = exact_manifest_entries(root, skipped)
    else:
        recorded = recorded_packages(root)
        source = (
            (repo, manifest, manifest.read_bytes())
            for repo, manifest in iter_manifests(root, recorded)
        )

    # Both sources yield one repository at a time. Resolve workspace aliases
    # within that group so earlier providers' TOML trees can be released.
    for repo, entries in groupby(source, key=itemgetter(0)):
        workspace: dict = {}
        manifests: dict[str, dict] = {}
        for _, manifest, contents in entries:
            try:
                table = tomllib.loads(contents.decode("utf-8"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
                skipped.append((rel(manifest, root), f"parse error: {exc}"))
                continue
            workspace.update(workspace_dependency_table(table))

            pkg = table.get("package")
            if not pkg or "name" not in pkg:
                continue  # virtual workspace root
            name = pkg["name"]
            publishable = pkg.get("publish", True) is not False
            path = rel(manifest, root)
            # Record every claimant. Private copies of names such as xtask
            # can co-exist, while a publishable copy makes the name contested.
            collisions[name].append({"manifest": path, "publishable": publishable})
            if name in packages:
                continue
            packages[name] = {"repo": repo, "manifest": path, "publishable": publishable}
            manifests[name] = table

        for name, table in manifests.items():
            order_edges[name] = dependency_names(table, DEP_SECTIONS_ORDERING, workspace)
            required_edges[name] = dependency_names(
                table, DEP_SECTIONS_ORDERING, workspace, skip_optional=True
            )
            dev_edges[name] = dependency_names(table, DEP_SECTIONS_REPORTED, workspace)

    first_party = set(packages)
    for name in packages:
        dev_edges[name].difference_update(order_edges[name])
        for graph in (order_edges, required_edges, dev_edges):
            graph[name].intersection_update(first_party)
            graph[name].discard(name)

    contested = {
        name: entries
        for name, entries in collisions.items()
        if len(entries) > 1 and sum(1 for e in entries if e["publishable"]) > 0
    }
    benign = {name for name, entries in collisions.items() if len(entries) > 1} - set(contested)
    return packages, order_edges, required_edges, dev_edges, skipped, contested, benign


def topo_layers(nodes: set[str], edges: dict[str, set[str]]):
    """Kahn layering restricted to `nodes`. Returns (layers, unresolved)."""
    dependents: dict[str, list[str]] = defaultdict(list)
    pending: dict[str, int] = {}
    for name in nodes:
        dependencies = edges[name] & nodes
        pending[name] = len(dependencies)
        for dependency in dependencies:
            dependents[dependency].append(name)
    ready = [name for name, count in pending.items() if not count]
    layers: list[list[str]] = []
    while ready:
        layers.append(sorted(ready))
        next_ready = []
        for name in ready:
            for dependent in dependents.get(name, ()):
                pending[dependent] -= 1
                if not pending[dependent]:
                    next_ready.append(dependent)
        ready = next_ready
    return layers, sorted(name for name, count in pending.items() if count)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parent.parent
    )
    parser.add_argument(
        "--json", action="store_true", help="emit machine-readable output"
    )
    parser.add_argument(
        "--include-unpublishable",
        action="store_true",
        help="also order crates marked publish = false (shows what a flip would require)",
    )
    parser.add_argument(
        "--exact-gitlinks",
        action="store_true",
        help="read manifests from the provider commits recorded by Atlas, ignoring dirty worktrees",
    )
    args = parser.parse_args()

    # Windows consoles default to a legacy codepage that mangles non-ASCII output.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    root = args.root
    packages, order_edges, required_edges, dev_edges, skipped, contested, benign = load_graph(
        root, exact_gitlinks=args.exact_gitlinks
    )

    selected = {
        n for n, meta in packages.items() if meta["publishable"] or args.include_unpublishable
    }
    layers, unresolved = topo_layers(selected, order_edges)
    # ADR 0060: a cycle that closes only through optional dependencies
    # is informational, not a blocker. The required-only run separates
    # the two cycle shapes; its result gates the exit code below.
    _, required_unresolved = topo_layers(selected, required_edges)
    status = (
        2 if args.exact_gitlinks and skipped else int(bool(required_unresolved or contested))
    )

    # A publishable crate depending on an unpublishable one can never publish as-is.
    blocked_by_unpublishable = {
        n: sorted(d for d in order_edges[n] if not packages[d]["publishable"])
        for n in selected
        if packages[n]["publishable"]
        and any(not packages[d]["publishable"] for d in order_edges[n])
    }

    if args.json:
        json.dump(
            {
                "layers": layers,
                "unresolved": unresolved,
                # The discriminator ADR 0060 names: True iff at least
                # one unresolved crate carries a required (non-optional)
                # dependency edge that closes a cycle. False means the
                # cycle is entirely through optional edges, which cargo
                # does not require to be on the registry at publish
                # time; only a True here fails the gate.
                "unresolved_includes_required": bool(required_unresolved),
                "required_unresolved": required_unresolved,
                "blocked_by_unpublishable": blocked_by_unpublishable,
                "packages": packages,
                "skipped": skipped,
                "contested_names": contested,
                "benign_duplicate_names": sorted(benign),
                "dev_only_edges": {k: sorted(v) for k, v in dev_edges.items() if v},
                "source": "committed_gitlinks" if args.exact_gitlinks else "worktrees",
            },
            sys.stdout,
            indent=2,
            sort_keys=True,
        )
        print()
        # Exit 0 when the cycle (if any) is entirely through optional
        # edges; ADR 0060 records the decision. A real cycle in the
        # required graph still fails the gate at exit 1, and a contested
        # registry name still fails at exit 1 — those are not the
        # optional-edge case.
        return status

    total = len(packages)
    pub = sum(1 for m in packages.values() if m["publishable"])
    print(f"Atlas publish order — {total} packages, {pub} publishable, {total - pub} publish = false")
    if args.exact_gitlinks:
        print("Source: provider commits recorded by the Atlas gitlinks")
    else:
        print("Source: current provider worktrees (may include uncommitted edits)")
    print()
    print("Wave 0 publishes first; every crate in a wave depends only on earlier waves.")
    print("A wave publishes in any internal order, so it parallelizes.")
    print()
    for i, layer in enumerate(layers):
        print(f"  wave {i} ({len(layer)}):")
        for name in layer:
            deps = sorted(order_edges[name] & selected)
            suffix = f"  <- {', '.join(deps)}" if deps else ""
            print(f"    {name}{suffix}")
        print()

    if blocked_by_unpublishable:
        print("BLOCKED — publishable crates depending on publish = false crates:")
        for name, deps in sorted(blocked_by_unpublishable.items()):
            print(f"  {name} needs {', '.join(deps)} published first")
        print()

    if unresolved:
        if required_unresolved:
            print("CYCLE — no total order over normal/build dependencies for:")
        else:
            print(
                "CYCLE — no total order, and it closes entirely through OPTIONAL "
                "dependencies:"
            )
            print(
                "  The required-only graph is acyclic, so the cycle exists"
                " only when the feature-gated edges are counted. Whether an"
                " optional dependency constrains publish order is a policy"
                " question, not a defect in these manifests."
            )
        for name in unresolved:
            print(f"  {name} <- {', '.join(sorted(order_edges[name] & selected))}")
        print()

    dev_cycles = {k: sorted(v) for k, v in dev_edges.items() if v and k in selected}
    if dev_cycles:
        print(f"dev-dependency-only first-party edges ({len(dev_cycles)} crates)")
        print("  These do not constrain publish order and may legally form cycles;")
        print("  they do matter for `cargo publish` without --no-verify.")
        for name, deps in sorted(dev_cycles.items()):
            print(f"    {name} <- {', '.join(deps)}")
        print()

    if contested:
        print("CONTESTED registry names — one crates.io name claimed by several manifests,")
        print("at least one of them publishable. Mark the internal copies publish = false.")
        for name, entries in sorted(contested.items()):
            print(f"  {name}:")
            for e in entries:
                flag = "PUBLISHABLE" if e["publishable"] else "publish = false"
                print(f"    {flag:<15} {e['manifest']}")
        print()

    if benign:
        print(f"duplicate names, all publish = false ({len(benign)}): {', '.join(sorted(benign))}")
        print("  Internal tooling reusing one name across repos; nothing reaches the registry.")
        print()

    if skipped:
        print(f"skipped manifests ({len(skipped)}):")
        for path, why in skipped:
            print(f"  {path}: {why}")

    return status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # surface the failure rather than a bare traceback
        print(f"publish-order: {exc}", file=sys.stderr)
        sys.exit(2)
