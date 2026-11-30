#!/usr/bin/env python3
"""Review budget (git_discipline: Cadence): changed lines per commit and per pull request.

    atlas-review-budget.py --rev REV [--base REF] [--default REF] [--scope commits|pr] [--label L]

`commits` counts each commit REV adds that neither BASE (the remote tip a push
extends) nor DEFAULT (the fetched default branch) reaches, a merged side
branch's commits included; a merge counts by `git diff-tree --cc`. `pr` counts
REV from its merge base with DEFAULT as one diff, so lines merged in from
DEFAULT never count. A PR carrying a `Transform:` commit under `--label
judge-required` instead sums the commit counts of its other commits. Each count
is added plus deleted lines, without lockfiles, `.snap` snapshots, files the
DEFAULT tree marks `linguist-generated` (never the change's own marker) and
lines git marks as moved. A board-only change is exempt, as is a `Transform:`
commit (read, never run) -- in a PR only under the label -- and a `rescue/`
push. User diff and attribute configuration is pinned, and git output is read
as bytes with files named by NUL-delimited lists, never by patch headers.
"""
from __future__ import annotations
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REVIEW_BUDGET = 400
EXEMPT_LABEL = "judge-required"
LOCKFILE_NAMES = frozenset({b"package-lock.json", b"pnpm-lock.yaml", b"go.sum"})
_CONFIG = (
    "color.diff.new=green", "color.diff.old=red", "color.diff.newMoved=bold cyan",
    "color.diff.oldMoved=bold blue", "color.diff.newMovedAlternative=bold yellow",
    "color.diff.oldMovedAlternative=bold magenta", "diff.submodule=short",
    "diff.renames=false", f"core.attributesFile={os.devnull}",
)
_DIFF = (
    "diff-tree", "-r", "--root", "--no-commit-id", "--no-ext-diff", "--no-textconv", "--text",
    "--no-renames", "--ignore-submodules=none", "--ws-error-highlight=none",
    "--diff-algorithm=myers", "--src-prefix=a/", "--dst-prefix=b/",
)
_MOVED = ("--color=always", "--color-moved=zebra", "--color-moved-ws=allow-indentation-change")
_SGR = re.compile(rb"\x1b\[([0-9;]*)m")


# A hook inherits GIT_DIR, GIT_INDEX_FILE and the pushing git's -c settings; none may steer a count.
_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_ATTR_NOSYSTEM": "1"}


def _git(root: Path, *args: str) -> bytes:
    config = [part for item in _CONFIG for part in ("-c", item)]
    return subprocess.run(
        ["git", "-C", str(root), "--no-replace-objects", *config, *args], capture_output=True,
        check=True, env=_ENV,
    ).stdout


def _words(root: Path, *args: str) -> list[str]:
    return _git(root, *args).decode().split()


def _sections(patch: bytes, parents: int) -> list[int]:
    """Changed lines of each file section of a patch, in order.

    A hunk line always begins with a marker column, so only git's own lines
    begin `diff` or `@@`; one parent counts what git colored as plain added or
    removed text (moved lines carry other slots), a combined diff any marked column.
    """
    counts, in_hunk = [], False
    for raw in patch.split(b"\n"):
        plain = _SGR.sub(b"", raw)
        if plain.startswith(b"diff "):
            counts.append(0)
            in_hunk = False
        elif plain.startswith(b"@@"):
            in_hunk = True
        elif in_hunk and plain:
            slot = _SGR.match(raw)
            if parents > 1:
                counts[-1] += any(mark in b"+-" for mark in plain[:parents])
            else:
                counts[-1] += (plain[:1], slot and slot.group(1)) in ((b"+", b"32"), (b"-", b"31"))
    return counts


def _per_path(root: Path, revs: tuple[str, ...], parents: int) -> dict[bytes, int]:
    """Changed lines per path between `revs` (a commit, or two trees)."""
    merge = ["--cc"] if parents > 1 else []
    raw = _git(root, *_DIFF, *merge, "--raw", "-z", *revs).split(b"\0")
    paths, kinds = raw[1:-1:2], raw[0:-1:2]
    if parents > 1:  # a combined diff keeps no file order worth trusting: one diff per path
        return {p: sum(_sections(_git(root, "--literal-pathspecs", *_DIFF, "--cc", "-p", *revs, "--", p.decode(
            "utf-8", "surrogateescape")), parents)) for p in paths}
    owners = [p for p, kind in zip(paths, kinds) for _ in range(1 + kind.endswith(b"T"))]
    sections = _sections(_git(root, *_DIFF, "-p", *_MOVED, *revs), 1)
    if len(sections) != len(owners):
        raise RuntimeError("the patch and the file list name different numbers of files")
    per_path = dict.fromkeys(paths, 0)
    for owner, lines in zip(owners, sections):
        per_path[owner] += lines
    return per_path


def _generated(root: Path, source: str, paths: list[bytes]) -> set[bytes]:
    """Paths the attributes of tree `source` mark generated, ignoring every other attribute file."""
    if not source or not paths:
        return set()
    # A blobless clone fetches an attribute file when first read, which the empty repository below cannot.
    for entry in _git(root, "ls-tree", "-r", "-z", source).split(b"\0")[:-1]:
        meta, name = entry.split(b"\t", 1)
        if name.rsplit(b"/", 1)[-1] == b".gitattributes":
            _git(root, "cat-file", "blob", meta.split()[2].decode())
    objects = _git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
    with tempfile.TemporaryDirectory(prefix="atlas-review-") as empty:
        subprocess.run(["git", "init", "-q", "--bare", empty], check=True, capture_output=True, env=_ENV)
        listing = subprocess.run(
            ["git", "--git-dir", empty, "-c", f"core.attributesFile={os.devnull}", "check-attr",
             "--source", source, "-z", "linguist-generated", "--stdin"],
            input=b"\0".join(paths) + b"\0", capture_output=True, check=True,
            env=_ENV | {"GIT_OBJECT_DIRECTORY": objects},
        ).stdout.split(b"\0")
    return {listing[i] for i in range(0, len(listing) - 2, 3) if listing[i + 2] in (b"set", b"true")}


def _lines(root: Path, source: str, *revs: str, parents: int = 1) -> int:
    per_path = _per_path(root, revs, parents)
    if per_path and all(p in {b"backlog.md", b"checklist.md", b"gap_audit.md"}
                        or (p.startswith(b"backlog/") and p.endswith(b".md")) for p in per_path):
        return 0
    generated = _generated(root, source, list(per_path))
    return sum(n for p, n in per_path.items() if not (
        p.rsplit(b"/", 1)[-1].endswith(b".lock") or p.rsplit(b"/", 1)[-1] in LOCKFILE_NAMES
        or p.endswith((b".snap", b".snap.new")) or p in generated))


def _transform(root: Path, rev: str) -> bool:
    return bool(_git(root, "log", "-1", "--format=%(trailers:key=Transform,valueonly)", rev).strip())


def review_failures(root: Path, rev: str, base: str = "", default: str = "", scope: str = "commits",
                    labels: tuple[str, ...] = (), ref: str = "", budget: int = REVIEW_BUDGET) -> list[str]:
    """The commits (`scope="commits"`) or the pull request (`"pr"`) over `budget`."""
    if scope == "commits" and ref.removeprefix("refs/heads/").startswith("rescue/"):
        return []
    source = _words(root, "rev-parse", "--verify", f"{default}^{{commit}}")[0] if default else ""
    commits = _words(root, "rev-list", rev, *(f"^{r}" for r in (base, source) if r))
    exempting = scope == "commits" or EXEMPT_LABEL in labels
    live = [c for c in commits if not (exempting and _transform(root, c))]

    def one(commit: str) -> int:
        parents = len(_words(root, "rev-list", "--parents", "-n", "1", commit)) - 1
        return _lines(root, source, commit, parents=parents)

    if scope == "commits":
        return [f"{c[:10]}: {n} changed lines" for c in live if (n := one(c)) > budget]
    if len(live) == len(commits):  # no exempt commit: the net diff from the merge base
        total = _lines(root, source, _words(root, "merge-base", source, rev)[0], rev) if commits else 0
    else:
        total = sum(map(one, live))
    return [f"pull request: {total} changed lines"] if total > budget else []


def _default_budget(root: Path, default: str) -> int | None:
    shown = subprocess.run(["git", "-C", str(root), "show", f"{default}:scripts/atlas-review-budget.py"],
                           capture_output=True, env=_ENV)
    found = re.search(rb"^REVIEW_BUDGET = (\d+)$", shown.stdout, re.M)
    return int(found.group(1)) if found else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--rev", required=True)
    parser.add_argument("--base", default="", help="remote tip the push extends")
    parser.add_argument("--default", default="", help="fetched default branch")
    parser.add_argument("--scope", choices=["commits", "pr"], default="commits")
    parser.add_argument("--ref", default="", help="pushed branch; a `rescue/` push is skipped")
    parser.add_argument("--label", action="append", default=[])
    args = parser.parse_args()
    if args.scope == "pr" and not args.default:
        parser.error("--scope pr needs --default")
    try:
        failures = review_failures(args.root.resolve(), args.rev, args.base, args.default, args.scope,
                                   tuple(args.label), args.ref)
    except (subprocess.CalledProcessError, RuntimeError) as error:
        print(f"review-budget: cannot count {args.rev}: {getattr(error, 'stderr', b'') or error}", file=sys.stderr)
        return 2
    inherited = _default_budget(args.root, args.default) if args.default else None
    if inherited not in (None, REVIEW_BUDGET):
        print(f"review-budget: this copy's budget is {REVIEW_BUDGET}; the default branch's is {inherited}",
              file=sys.stderr)
    for line in failures:
        print(f"review-budget: FAIL {line}, over the {REVIEW_BUDGET}-line review budget")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
