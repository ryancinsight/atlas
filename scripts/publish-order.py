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
import sys
import tomllib
from collections import defaultdict
from collections.abc import Iterator
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from typing import NamedTuple

from atlas_git_process import clean_process_env
from lockfile import GitUnavailable, read_blobs, run_git

# Directories under repos/ that are not part of the recorded stack. Anything not
# in .gitmodules is local work (README "Revision contract"); the private
# consumer is additionally never named in stack artifacts.
DEP_SECTIONS_ORDERING = ("dependencies", "build-dependencies")
DEP_SECTIONS_REPORTED = ("dev-dependencies",)
EXCLUDED_DIRECTORIES = {"target", "worktrees"}


def _packages_from_gitmodules(root: Path, contents: bytes) -> set[str]:
    """Read direct Atlas member paths using Git's config grammar."""
    entries = run_git(["config", "--no-includes", "--null", "--file", "-", "--list"],
                      root, stdin=contents, env=clean_process_env())
    packages = set()
    for entry in entries.split(b"\0"):
        key, _, path = entry.partition(b"\n")
        if key.startswith(b"submodule.") and key.endswith(b".path") and path.startswith(b"repos/"):
            name = path.removeprefix(b"repos/")
            if b"/" not in name and name not in {b"", b".", b".."}:
                packages.add(name.decode("utf-8"))
    return packages


def recorded_packages(root: Path) -> set[str]:
    """Return the submodule directory names recorded in .gitmodules."""
    gitmodules = root / ".gitmodules"
    if not gitmodules.is_file():
        raise SystemExit(f"{gitmodules} not found; run from the Atlas root")
    return _packages_from_gitmodules(root, gitmodules.read_bytes())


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


def committed_tree(root: Path, revision: str, *paths: str) -> Iterator[tuple[str, str, bytes]]:
    """Yield the mode, object ID and path for each entry in a committed tree."""
    listing = run_git(["ls-tree", "--full-tree", "-r", "-z", revision, "--", *paths], root, env=clean_process_env())
    for record in listing.split(b"\0"):
        if record:
            header, path = record.split(b"\t", 1)
            mode, _, object_id = header.decode("ascii").split()
            yield mode, object_id, path


def manifest_objects(root: Path, revision: str, skipped: list[tuple[str, str]],
                     prefix: str = "") -> dict[str, str]:
    """Read the manifest identities in a commit, reporting non-regular inputs."""
    manifests = {}
    for mode, object_id, raw_path in committed_tree(root, revision):
        if raw_path.rsplit(b"/", 1)[-1] != b"Cargo.toml":
            continue
        path = raw_path.decode("utf-8")
        if EXCLUDED_DIRECTORIES.intersection(path.split("/")[:-1]):
            continue
        if mode not in {"100644", "100755"}:
            skipped.append((prefix + path, "manifest is not a regular file"))
            continue
        manifests[path] = object_id
    return manifests


class ExactSnapshot(NamedTuple):
    """Pinned Git revisions and the manifest object IDs observed in them."""

    atlas_revision: str
    gitlinks: dict[str, str | None]
    manifest_objects: dict[str, str]


def exact_snapshot(root: Path, ref: str = "HEAD") -> ExactSnapshot:
    revision = run_git(
        ["rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"], root
    ).decode("ascii").strip()
    packages = _packages_from_gitmodules(root, run_git(["show", f"{revision}:.gitmodules"], root))
    if not packages:
        raise GitUnavailable(f"{revision}:.gitmodules has no registered Atlas members")
    gitlinks = {
        path.decode("utf-8"): object_id
        for mode, object_id, path in committed_tree(root, revision, "repos")
        if mode == "160000"
    }
    return ExactSnapshot(
        revision, {repo: gitlinks.get(f"repos/{repo}") for repo in sorted(packages)}, {}
    )


def exact_manifest_entries(
    root: Path, snapshot: ExactSnapshot, skipped: list[tuple[str, str]],
) -> Iterator[tuple[str, Path, bytes]]:
    """Read only the pinned member manifests and record their blob identities."""
    snapshot.manifest_objects.update(manifest_objects(root, snapshot.atlas_revision, skipped))
    for repo, pin in snapshot.gitlinks.items():
        member_path = f"repos/{repo}"
        provider = root / member_path
        if pin is None:
            skipped.append((member_path, "no committed gitlink"))
            continue
        try:
            manifests = manifest_objects(provider, pin, skipped, f"{member_path}/")
            blobs = read_blobs(provider, sorted(set(manifests.values())), env=clean_process_env())
        except (GitUnavailable, UnicodeError) as exc:
            skipped.append((member_path, f"{pin}: {exc}"))
            continue
        for path, object_id in manifests.items():
            snapshot.manifest_objects[f"{member_path}/{path}"] = object_id
            yield repo, provider / path, blobs[object_id]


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


def load_graph(root: Path, *, exact_gitlinks: bool = False, snapshot: ExactSnapshot | None = None):
    """Return package metadata, dependency graphs, and manifest diagnostics."""
    packages: dict[str, dict] = {}
    order_edges: dict[str, set[str]] = {}
    required_edges: dict[str, set[str]] = {}
    dev_edges: dict[str, set[str]] = {}
    skipped: list[tuple[str, str]] = []
    collisions: dict[str, list[dict]] = defaultdict(list)

    if exact_gitlinks or snapshot is not None:
        source = exact_manifest_entries(root, snapshot or exact_snapshot(root), skipped)
    else:
        recorded = recorded_packages(root)
        source = (
            (repo, manifest, manifest.read_bytes())
            for repo, manifest in iter_manifests(root, recorded)
        )

    # Resolve each crate against its workspace while retaining one member at a time.
    for repo, entries in groupby(source, key=itemgetter(0)):
        workspaces = {}
        manifests = []
        for _, manifest, contents in entries:
            try:
                table = tomllib.loads(contents.decode("utf-8"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
                skipped.append((rel(manifest, root), f"parse error: {exc}"))
                continue
            if "workspace" in table:
                workspaces[manifest.parent] = table
            pkg = table.get("package")
            if pkg and "name" in pkg:
                manifests.append((manifest, table, pkg))

        for manifest, table, pkg in manifests:
            if "workspace" in pkg:
                workspace_path = Path(os.path.normpath(manifest.parent / pkg["workspace"]))
                workspace = workspaces.get(workspace_path, {})
            else:
                workspace = next((workspaces[p] for p in manifest.parents if p in workspaces), {})
            inherited = workspace_dependency_table(workspace)
            publish = pkg.get("publish", True)
            if isinstance(publish, dict) and publish.get("workspace") is True:
                publish = workspace.get("workspace", {}).get("package", {}).get("publish", True)
            name = pkg["name"]
            publishable = publish is not False
            path = rel(manifest, root)
            # Record every claimant. Private copies of names such as xtask
            # can co-exist, while a publishable copy makes the name contested.
            collisions[name].append({"manifest": path, "publishable": publishable})
            if name in packages:
                continue
            packages[name] = {"repo": repo, "manifest": path, "publishable": publishable}
            order_edges[name] = dependency_names(table, DEP_SECTIONS_ORDERING, inherited)
            required_edges[name] = dependency_names(
                table, DEP_SECTIONS_ORDERING, inherited, skip_optional=True
            )
            dev_edges[name] = dependency_names(table, DEP_SECTIONS_REPORTED, inherited)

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
    parser.add_argument(
        "--atlas-revision", help="Atlas commit for --exact-gitlinks (default: HEAD)",
    )
    args = parser.parse_args()
    if args.atlas_revision is not None and not args.exact_gitlinks:
        parser.error("--atlas-revision requires --exact-gitlinks")

    # Windows consoles default to a legacy codepage that mangles non-ASCII output.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    root = args.root
    snapshot = exact_snapshot(root, args.atlas_revision or "HEAD") if args.exact_gitlinks else None
    packages, order_edges, required_edges, dev_edges, skipped, contested, benign = load_graph(
        root, snapshot=snapshot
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
                **({"snapshot": snapshot._asdict()} if snapshot is not None else {}),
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
        print(f"Source: provider commits recorded by Atlas {snapshot.atlas_revision}")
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
