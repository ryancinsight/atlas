#!/usr/bin/env python3
"""Budget gate for PM boards and tracked images.

Two artifact classes grow without bound unless something measures them, and
by the time this gate was written nothing did: RITK's `backlog.md`,
`checklist.md`, and `gap_audit.md` stood at 6,325, 7,609, and 7,570 lines
against a 1,000-line budget, atlas's own at 14,754, 7,910, and 16,338, and
RITK carried 15 MB of tracked screenshots (twenty over 300 KB, one at 1.5 MB)
committed as per-item evidence. Both classes are mechanically remediable --
compaction is scripted (`atlas-board-compact.py`) and an evidence capture
belongs in the PR body or run-output -- so the policy makes them hard gates
rather than ratcheted debt classes (context_and_memory: artifact
compaction; documentation_discipline: report-file genre).

Ratchet-to-budget semantics, so wiring the gate does not block every
repository whose history already exceeds it:

* a board under budget must stay under budget;
* a board over budget may not grow -- a push or PR that adds lines to it
  fails, one that shrinks or holds it passes with the overage reported;
* a tracked image over the byte budget may not be added or modified; an
  existing oversized image passes until touched.

A board past about forty open items moves its item bodies to per-item
files (`backlog/<anchor>.md`) with `backlog.md` as their generated index
(`atlas-board-index.py`); `backlog.md`'s line count here folds in every
`backlog/*.md` file so the 1,000-line board budget still bounds the whole
board. Each item file additionally carries its own fifteen-line budget,
reported (never gated -- a real item can legitimately run long) as
`items_over_budget` and, under `check`, as `INFO` lines.

A board's identity is its canonical name, not its spelling. Four member
repositories track `CHECKLIST.md`, and matching the path case-sensitively
bounded none of them: they reported `pm_lines_over_budget: 0` while carrying
1,156 to 4,328 lines, so a gate could not see the largest boards in the
stack. The three canonical names are resolved per repository by their
canonical name (`_board_paths`), and a board is ratcheted by that identity
too, so a case-only rename between `--base` and the pushed revision does not
read as one board vanishing and another appearing. Every other lookup keeps
`_exact_path`'s case sensitivity: `BACKLOG/item.MD` is still not
`backlog/item.md`.

Without `--base` there is nothing to ratchet against, and every overage
fails. `report` prints the three counts the conformance scanner records per
member (`pm_lines_over_budget`, `oversized_tracked_images`,
`items_over_budget`).

    python scripts/atlas-artifact-budget.py check --base origin/main --rev HEAD
    python scripts/atlas-artifact-budget.py check --root repos/ritk --base "$base"
    python scripts/atlas-artifact-budget.py report --root repos/metis

`review` is a separate mode, so the budget binds only where a hook or workflow
calls it. It counts the changed lines (added plus deleted) of each commit a
push adds (`--scope commits`) or of a pull request from its merge base
(`--scope pr`), leaving out lockfiles, `.snap` snapshots, `linguist-generated`
files of the commit's own tree, and lines git marks as moved. Board-only
changes and `rescue/` branches are exempt, and so is a `Transform:` trailer
(read, never run), in a pull request only with `--label judge-required`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PM_FILES = ("backlog.md", "checklist.md", "gap_audit.md")
IMAGE_SUFFIXES = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
)
LINE_BUDGET = 1000
IMAGE_BUDGET_BYTES = 200 * 1024
# Past about forty open items a board moves its bodies to per-item files
# (`backlog/<anchor>.md`) and `backlog.md` becomes their generated index
# (context_and_memory: Boards). Fifteen lines is that per-item budget --
# report-only, never a gate: an item narrating real delivered work
# legitimately runs long, and the board's own 1,000-line ceiling (below)
# already bounds the total.
ITEM_BUDGET = 15


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, check=True, encoding="utf-8",
        errors="replace",
    ).stdout


def _is_git_checkout(root: Path) -> bool:
    """True for a working tree git can query, false for an archived snapshot.

    The conformance scanner extracts a recorded revision with `git archive`
    and writes a `.git` marker file (`gitdir: archived <sha>`) so its
    provider gate admits the snapshot; that marker names no gitdir, so the
    snapshot is walked, never queried.
    """
    marker = root / ".git"
    if marker.is_dir():
        return True
    if not marker.is_file():
        return False
    text = marker.read_text(encoding="utf-8", errors="replace").strip()
    if not text.startswith("gitdir:"):
        return False
    target = text[len("gitdir:"):].strip()
    return (root / target).exists() or Path(target).exists()


def _is_checkout_top_level(root: Path) -> bool:
    """True when `root` is the top level of its own git checkout.

    `git -C <root>` finds an enclosing repository, and `ls-tree` run from a
    subdirectory lists only that subdirectory, so a plain directory inside
    another repository (untracked, or an uninitialised submodule) would read
    every board as absent. An initialised submodule is its own top level.
    """
    top = _git(root, "rev-parse", "--show-toplevel").strip()
    return os.path.normcase(os.path.realpath(top)) == os.path.normcase(
        os.path.realpath(root)
    )


def _line_count(text: str) -> int:
    return text.count("\n") + (0 if text.endswith("\n") or not text else 1)


def _exact_path(root: Path, relative: str) -> Path | None:
    """Match Git's case-sensitive names on case-insensitive filesystems too."""
    current = root
    for name in relative.split("/"):
        if not current.is_dir():
            return None
        match = next((entry for entry in current.iterdir() if entry.name == name), None)
        if match is None:
            return None
        current = match
    return current


def _item_file_paths(root: Path, ref: str | None) -> list[str]:
    """Relative paths of `backlog/*.md` at `ref` (or the working tree)."""
    if ref is None:
        item_dir = _exact_path(root, "backlog")
        if item_dir is None or not item_dir.is_dir():
            return []
        return [
            f"backlog/{p.name}" for p in sorted(item_dir.iterdir())
            if p.is_file() and p.suffix == ".md"
        ]
    listing = _git(root, "ls-tree", "-r", "--name-only", ref, "--", "backlog/")
    return [line for line in listing.splitlines() if line.endswith(".md")]


def _read_text(root: Path, relpath: str, ref: str | None) -> str:
    if ref is None:
        path = _exact_path(root, relpath)
        return (
            path.read_text(encoding="utf-8", errors="replace")
            if path is not None and path.is_file() else ""
        )
    return _git(root, "show", f"{ref}:{relpath}")


def _board_paths(root: Path, ref: str | None = None) -> list[str]:
    """Tracked paths of this repository's boards, resolved by canonical name.

    A board is the file a repository tracks under a canonical `PM_FILES` name,
    whatever case it spells: `CHECKLIST.md` is the checklist board in the four
    members that spell it that way, and skipping it bounded nothing there.
    Paths are returned rather than one match per canonical name because a
    case-sensitive filesystem can legitimately hold two spellings, and each
    counts; on a case-insensitive filesystem the directory listing yields one
    entry either way, so no board is double counted.
    """
    canonical = {name.lower() for name in PM_FILES}
    if ref is None:
        if not root.is_dir():
            return []
        found = [
            entry.name for entry in root.iterdir()
            if entry.is_file() and entry.name.lower() in canonical
        ]
    else:
        listing = _git(root, "ls-tree", "--name-only", ref)
        found = [line for line in listing.splitlines() if line.lower() in canonical]
    return sorted(found)


def board_lines(root: Path, ref: str | None = None) -> dict[str, int]:
    """Line count per board present at `ref` (or in the tree when None),
    keyed by the path the repository tracks for it.

    `backlog.md`'s count folds in its per-item files under `backlog/`
    (`backlog/<anchor>.md`): the board-compaction migration moved item
    bodies there, so the 1,000-line board budget bounds the index plus its
    items together -- the same total a pre-migration single-file board
    would have carried, measured across the files it now spans.
    """
    counts: dict[str, int] = {}
    for relpath in _board_paths(root, ref):
        total = _line_count(_read_text(root, relpath, ref))
        if relpath.lower() == "backlog.md":
            for item_path in _item_file_paths(root, ref):
                total += _line_count(_read_text(root, item_path, ref))
        counts[relpath] = total
    return counts


def _ratchet_previous(counts: dict[str, int], name: str) -> int | None:
    """The base count for the board `name`, tolerating a case-only rename.

    Boards ratchet by canonical identity, so a repository that renamed
    `CHECKLIST.md` to `checklist.md` between `--base` and the pushed revision
    compares against the same board rather than reading as one that vanished.
    """
    if name in counts:
        return counts[name]
    lowered = name.lower()
    return next((n for path, n in counts.items() if path.lower() == lowered), None)


def oversized_item_files(
    root: Path, ref: str | None = None, item_budget: int = ITEM_BUDGET
) -> dict[str, int]:
    """Line count for every `backlog/*.md` item file over the per-item
    budget. Report-only: see `ITEM_BUDGET`."""
    result: dict[str, int] = {}
    for item_path in _item_file_paths(root, ref):
        n = _line_count(_read_text(root, item_path, ref))
        if n > item_budget:
            result[item_path] = n
    return result


def tracked_images(root: Path, ref: str | None = None) -> dict[str, int]:
    """Byte size per tracked image path at `ref`, or in the tree when None.

    A tree without `.git` is an archived snapshot of a revision (the
    conformance scanner scans those): every file in it is tracked by
    construction, so the walk is the listing.
    """
    sizes: dict[str, int] = {}
    listing: str | None = None
    if ref is not None or _is_git_checkout(root):
        target = ref or "HEAD"
        try:
            listing = _git(root, "ls-tree", "-r", "-l", "-z", target)
        except subprocess.CalledProcessError:
            # A requested revision is a measurement this gate cannot skip.
            if ref is not None:
                raise
            # No revision was requested: a fixture checkout with an unborn
            # HEAD is measured as a tree, exactly like an archived snapshot.
    if listing is not None:
        for entry in listing.split("\0"):
            if not entry:
                continue
            meta, _, path = entry.partition("\t")
            fields = meta.split()
            if len(fields) < 4 or fields[1] != "blob":
                continue
            if Path(path).suffix.lower() in IMAGE_SUFFIXES:
                sizes[path] = int(fields[3])
        if ref is None:
            # The working tree may hold a modified or added image not yet
            # committed; measure what a commit would record.
            for path in list(sizes):
                live = root / path
                if live.is_file():
                    sizes[path] = live.stat().st_size
        return sizes
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            if Path(name).suffix.lower() in IMAGE_SUFFIXES:
                full = Path(dirpath) / name
                sizes[full.relative_to(root).as_posix()] = full.stat().st_size
    return sizes


def counts(root: Path, line_budget: int = LINE_BUDGET,
           image_budget: int = IMAGE_BUDGET_BYTES,
           item_budget: int = ITEM_BUDGET) -> dict[str, int]:
    """The conformance classes for `root`."""
    over = sum(max(0, n - line_budget) for n in board_lines(root).values())
    big = sum(1 for size in tracked_images(root).values() if size > image_budget)
    items_over = len(oversized_item_files(root, item_budget=item_budget))
    return {
        "pm_lines_over_budget": over,
        "oversized_tracked_images": big,
        "items_over_budget": items_over,
    }


def evaluate(root: Path, base: str | None, line_budget: int = LINE_BUDGET,
             image_budget: int = IMAGE_BUDGET_BYTES,
             rev: str | None = None) -> tuple[list[str], list[str]]:
    """Return (failures, warnings) under ratchet-to-budget semantics.

    `rev` evaluates that revision's tree instead of the working tree: a
    pre-push hook judges the commit being pushed, and in a shared tree the
    working copy carries peers' uncommitted state the push does not.
    """
    failures: list[str] = []
    warnings: list[str] = []
    now = board_lines(root, rev)
    before = board_lines(root, base) if base else {}
    for name, lines in sorted(now.items()):
        if lines <= line_budget:
            continue
        overage = lines - line_budget
        previous = _ratchet_previous(before, name)
        if base is None:
            failures.append(
                f"{name}: {lines} lines, {overage} over the {line_budget}-line budget"
            )
        elif previous is None or lines > previous:
            failures.append(
                f"{name}: {lines} lines ({overage} over budget) and grew from "
                f"{previous if previous is not None else 'absent'} at {base}"
            )
        else:
            warnings.append(
                f"{name}: {lines} lines ({overage} over budget); held or shrank "
                f"from {previous} at {base} -- compact before it grows"
            )
    images_now = tracked_images(root, rev)
    images_before = tracked_images(root, base) if base else {}
    for path, size in sorted(images_now.items()):
        if size <= image_budget:
            continue
        kib = size // 1024
        if base is None or images_before.get(path) != size:
            failures.append(
                f"{path}: {kib} KiB tracked image over the {image_budget // 1024} KiB "
                "budget (evidence captures go in the PR body or run-output; a manual "
                "figure is lossless-optimized or downscaled in place)"
            )
        else:
            warnings.append(f"{path}: {kib} KiB tracked image over budget, unchanged")
    return failures, warnings


# Review budget, git_discipline: Cadence: "each commit and each PR stays inside
# the committed review budget (default 400 changed lines, added plus deleted)".
REVIEW_BUDGET = 400
EXEMPT_LABEL = "judge-required"
LOCKFILE_NAMES = frozenset({"package-lock.json", "pnpm-lock.yaml", "go.sum"})
SNAPSHOT_SUFFIXES = (".snap", ".snap.new")
# User colour and diff configuration must not change a count: every color slot
# and each option that alters which lines a diff reports is pinned here.
_NEW_SLOT, _OLD_SLOT = "32", "31"
_DIFF_CONFIG = {
    "color.diff.new": "green", "color.diff.old": "red",
    "color.diff.newMoved": "bold cyan", "color.diff.oldMoved": "bold blue",
    "color.diff.newMovedAlternative": "bold yellow",
    "color.diff.oldMovedAlternative": "bold magenta",
    "core.quotepath": "false", "core.attributesFile": os.devnull,
}
_DIFF_OPTIONS = (
    "--color-moved=zebra", "--color-moved-ws=allow-indentation-change",
    "--no-ext-diff", "--no-textconv", "--no-renames", "--no-relative",
    "--ws-error-highlight=none", "--diff-algorithm=myers",
    "--ignore-submodules=none", "--src-prefix=a/", "--dst-prefix=b/",
)
_SGR = re.compile(r"\x1b\[([0-9;]*)m")
_HEADER = re.compile(r"diff --(?:git a/(?P<pair>.+)|(?:cc|combined) (?P<merge>.+))$")


def _is_excluded(path: str, generated: set[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (name.endswith(".lock") or name in LOCKFILE_NAMES
            or path.endswith(SNAPSHOT_SUFFIXES) or path in generated)


def _is_board_path(path: str) -> bool:
    lowered = path.lower()
    return lowered in {n.lower() for n in PM_FILES} or (lowered.startswith("backlog/") and lowered.endswith(".md"))


def _patch_lines(patch: str, parents: int) -> dict[str, int]:
    """Changed lines per path of a colored one-parent patch or a `--cc` patch.

    One parent counts only lines git colored as plain added or removed text
    (moved lines carry other slots); a combined diff counts any marked column.
    """
    per_path: dict[str, int] = {}
    path, in_hunk = None, False
    for raw in patch.split("\n"):
        plain = _SGR.sub("", raw)
        header = _HEADER.match(plain)
        if header:
            pair = header.group("pair")
            path = pair[: (len(pair) - 3) // 2] if pair else header.group("merge")
            per_path[path], in_hunk = 0, False
        elif plain.startswith("@@"):
            in_hunk = True
        elif path is not None and in_hunk and plain:
            if parents > 1:
                counted = any(mark in "+-" for mark in plain[:parents])
            else:
                slot = _SGR.match(raw)
                counted = (plain[0], slot and slot.group(1)) in (
                    ("+", _NEW_SLOT), ("-", _OLD_SLOT))
            per_path[path] += counted
    return per_path


def _count(root: Path, tip: str, *diff: str, parents: int) -> tuple[int, set[str]]:
    """Changed lines of the `git` diff command `diff`, and the paths it touches."""
    config = [part for key, value in _DIFF_CONFIG.items() for part in ("-c", f"{key}={value}")]
    color = "--color=always" if parents <= 1 else "--color=never"
    per_path = _patch_lines(_git(root, *config, *diff, color, *_DIFF_OPTIONS), parents)
    generated: set[str] = set()
    if per_path:
        listing = subprocess.run(
            ["git", "-C", str(root), "-c", f"core.attributesFile={os.devnull}",
             "check-attr", f"--source={tip}", "-z", "linguist-generated", "--stdin"],
            input="\0".join(per_path) + "\0", capture_output=True, text=True,
            check=True, encoding="utf-8",
        ).stdout.split("\0")
        generated = {
            listing[i] for i in range(0, len(listing) - 2, 3)
            if listing[i + 2] in ("set", "true")
        }
    lines = sum(n for path, n in per_path.items() if not _is_excluded(path, generated))
    return lines, set(per_path)


def has_transform(root: Path, rev: str) -> bool:
    return bool(_git(root, "log", "-1", "--format=%(trailers:key=Transform,valueonly)", rev).strip())


def _board_only(paths: set[str]) -> bool:
    return bool(paths) and all(map(_is_board_path, paths))


def commit_changed_lines(root: Path, rev: str) -> tuple[int, str | None]:
    """Changed lines of one commit, and why it is exempt when it is.

    A `Transform:` trailer is read, never run; a merge counts `git show --cc`.
    """
    if has_transform(root, rev):
        return 0, "Transform trailer"
    parents = len(_git(root, "rev-list", "--parents", "-n", "1", rev).split()) - 1
    lines, paths = _count(root, rev, "show", "--cc", "--format=", rev, parents=parents)
    return (0, "board-only") if _board_only(paths) else (lines, None)


def pull_request_changed_lines(
    root: Path, base: str, rev: str, exempt_transforms: bool
) -> tuple[int, str | None]:
    """Changed lines from the merge base of `base` and `rev` to `rev`.

    With `exempt_transforms`, a `Transform:` commit is left out by diffing each
    run of other first-parent commits from its first commit's parent to its
    last, so a commit built on the transform's output counts only itself.
    """
    merge_base = _git(root, "merge-base", base, rev).strip()
    chain = _git(root, "rev-list", "--first-parent", "--reverse", f"{merge_base}..{rev}").split()
    exempt = {c for c in chain if exempt_transforms and has_transform(root, c)}
    runs: list[tuple[str, str]] = []
    if not exempt:
        runs = [(merge_base, rev)] if chain else []
    else:
        first = last = None
        for commit in chain:
            if commit in exempt:
                if first:
                    runs.append((first, last))
                first = None
            else:
                first, last = first or f"{commit}^", commit
        if first:
            runs.append((first, last))
    lines, paths = 0, set()
    for start, end in runs:
        run_lines, run_paths = _count(root, end, "diff", start, end, parents=1)
        lines, paths = lines + run_lines, paths | run_paths
    return (0, "board-only") if _board_only(paths) else (lines, None)


def review_failures(
    root: Path, base: str, rev: str, scope: str, ref: str = "",
    labels: tuple[str, ...] = (), budget: int = REVIEW_BUDGET,
) -> list[str]:
    """Commits (`scope="commits"`) or the pull request (`"pr"`) over `budget`."""
    if ref.removeprefix("refs/heads/").startswith("rescue/"):
        return []
    if scope == "pr":
        lines, _ = pull_request_changed_lines(root, base, rev, EXEMPT_LABEL in labels)
        return [f"pull request: {lines} changed lines"] if lines > budget else []
    commits = _git(root, "rev-list", "--first-parent", "--reverse", f"{base}..{rev}").split()
    counted = [(commit, commit_changed_lines(root, commit)[0]) for commit in commits]
    return [f"{commit[:10]}: {lines} changed lines" for commit, lines in counted if lines > budget]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", nargs="?", default="check", choices=["check", "report", "review"])
    parser.add_argument("--root", type=Path, default=Path.cwd(),
                        help="repository root (default: current directory)")
    parser.add_argument("--base", metavar="REF",
                        help="revision to ratchet against; without it every overage fails")
    parser.add_argument("--rev", metavar="REF",
                        help="evaluate this revision's tree instead of the working tree")
    parser.add_argument("--line-budget", type=int, default=LINE_BUDGET)
    parser.add_argument("--image-budget-bytes", type=int, default=IMAGE_BUDGET_BYTES)
    parser.add_argument("--item-budget", type=int, default=ITEM_BUDGET)
    parser.add_argument("--scope", choices=["commits", "pr"], default="commits",
                        help="review: count each pushed commit, or the pull request diff")
    parser.add_argument("--ref", default="", help="review: pushed branch; `rescue/` is skipped")
    parser.add_argument("--label", action="append", default=[],
                        help="review: a label the pull request carries")
    parser.add_argument("--review-budget", type=int, default=REVIEW_BUDGET)
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_dir():
        print(f"no such directory: {root}", file=sys.stderr)
        return 2
    if args.mode == "report":
        print(json.dumps(
            counts(root, args.line_budget, args.image_budget_bytes, args.item_budget)
        ))
        return 0
    if args.mode == "review":
        if not (args.base and args.rev):
            print("artifact-budget: review needs --base and --rev", file=sys.stderr)
            return 2
        try:
            failures = review_failures(root, args.base, args.rev, args.scope, args.ref,
                                       tuple(args.label), args.review_budget)
        except subprocess.CalledProcessError as error:
            print(f"artifact-budget: cannot count {args.rev}: {(error.stderr or '').strip()}",
                  file=sys.stderr)
            return 2
        for line in failures:
            print(f"artifact-budget: FAIL {line}, over the {args.review_budget}-line review budget")
        return 1 if failures else 0
    # A requested revision that git cannot read is a measurement the gate
    # cannot make. Before this, each reader caught the failure and returned an
    # empty listing, so a non-checkout root or an unknown `--rev`/`--base`
    # measured zero lines and printed "within budget" (exit 0).
    try:
        if (args.base or args.rev) and not _is_checkout_top_level(root):
            print(
                f"artifact-budget: {root} is not the top level of its own git "
                "checkout; the requested revisions would be read from an "
                "enclosing repository",
                file=sys.stderr,
            )
            return 2
        failures, warnings = evaluate(root, args.base, args.line_budget,
                                      args.image_budget_bytes, rev=args.rev)
        # Per-item-file report: visibility only, never a gate (ITEM_BUDGET).
        oversized_items = oversized_item_files(root, args.rev, args.item_budget)
    except subprocess.CalledProcessError as error:
        command = error.cmd if isinstance(error.cmd, str) else " ".join(error.cmd)
        detail = (error.stderr or "").strip() or f"exit {error.returncode}"
        print(
            f"artifact-budget: cannot read the requested revision: {detail}",
            file=sys.stderr,
        )
        print(f"artifact-budget: from `{command}`", file=sys.stderr)
        return 2
    for line in warnings:
        print(f"artifact-budget: WARN {line}")
    for line in failures:
        print(f"artifact-budget: FAIL {line}")
    if oversized_items:
        print(
            f"artifact-budget: INFO {len(oversized_items)} item file(s) over the "
            f"{args.item_budget}-line per-item budget:"
        )
        for path, lines in sorted(oversized_items.items()):
            print(f"  {path}: {lines} lines")
    if failures:
        sys.stdout.flush()
        print(
            "artifact-budget: boards compact with scripts/atlas-board-compact.py "
            "(done items delete; open items stay under their per-item budget); "
            "oversized images leave git.",
            file=sys.stderr,
        )
        return 1
    if not warnings:
        print("artifact-budget: boards and tracked images within budget")
    return 0


if __name__ == "__main__":
    sys.exit(main())
