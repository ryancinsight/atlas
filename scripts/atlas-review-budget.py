#!/usr/bin/env python3
"""Review budget (git_discipline: Cadence): source file size, changed lines per commit, and pull request guidance.

    atlas-review-budget.py --rev REV [--base REF] [--default REF] [--scope commits|pr] [--labels CSV]

`commits` counts each commit REV adds that neither BASE (the remote tip a push
extends) nor DEFAULT (the fetched default branch) reaches, a merged side
branch's commits included; a merge counts by `git diff-tree --cc`. `pr` counts
REV from its merge base with DEFAULT as one diff, so lines merged in from
DEFAULT never count. A count is added plus deleted lines, without lockfiles,
`.snap` snapshots, files the DEFAULT tree marks `linguist-generated` (never the
change's own marker), binary files and lines git marks as moved. A board-only
change is exempt, as is a `rescue/` push. Diffs run in an empty repository over
the real objects, so user configuration and attribute files steer neither git's
binary detection nor the count; output is read as bytes and files are named by
NUL-delimited lists, never by patch headers.

Source files must have fewer than 400 physical lines; existing oversized paths
may shrink or stay the same, but not grow. Only changed regular source paths
are examined against the merge base, not unmodified historical debt. Trusted
base-generated sources retain their existing exclusion. This final-tree
ratchet is separate from the review count and is not waived by Transform.
Commit counts must be below 2,000; pull request counts at or above 10,000
produce review guidance, not an alternative to correctness gates.

A non-merge commit with a `Transform:` trailer (read, never run) on the
first-parent line of REV is exempt when the pull request's LABELS
(comma-separated, empty for none) include `judge-required`. A merge, and a
`Transform:` commit that reaches REV only through a merge, count like any other
commit. Without `--labels`, as in a hook with no label source, `commits`
exempts on the trailer alone and says so; `pr` never does. A pull request with
an exempt commit counts each run of the other first-parent commits as the diff
from the run's start to its end, a run starting after each exempt commit and
after each merge from DEFAULT, which counts by `--cc`. Lines a later commit
rewrites therefore count once.
"""
from __future__ import annotations
import argparse
import os
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

SOURCE_FILE_LIMIT = 400
COMMIT_LIMIT = 2000
PR_REVIEW_TARGET = 10000
SOURCE_SUFFIXES = frozenset({
    b".rs", b".py", b".pyi", b".sh", b".bash", b".zsh", b".fish", b".ps1", b".psm1", b".bat", b".cmd",
    b".c", b".h", b".cc", b".cpp", b".cxx", b".hpp", b".hxx", b".cu", b".cuh",
    b".m", b".mm", b".s", b".asm", b".f", b".f90", b".f95", b".cl",
    b".js", b".jsx", b".mjs", b".cjs", b".ts", b".tsx", b".swift", b".kt",
    b".kts", b".java", b".go", b".cs", b".fs", b".fsx", b".vb", b".scala",
    b".wgsl", b".metal", b".glsl", b".vert", b".frag", b".comp", b".geom",
    b".tesc", b".tese", b".hlsl", b".slang", b".sql",
    b".jl", b".r", b".rb", b".php", b".lua", b".zig", b".nim", b".dart", b".pl", b".pm", b".tcl",
    b".cmake", b".mk", b".mak", b".make", b".ninja", b".bazel", b".bzl", b".gradle", b".gni", b".gn",
})
BUILD_NAMES = frozenset({b"makefile", b"gnumakefile", b"cmakelists.txt", b"meson.build",
                         b"meson_options.txt", b"build.ninja", b"build", b"workspace",
                         b"dockerfile", b"containerfile"
})
EXEMPT_LABEL = "judge-required"
LOCKFILE_NAMES = frozenset({b"package-lock.json", b"pnpm-lock.yaml", b"go.sum"})
_CONFIG = (
    "color.diff.new=green", "color.diff.old=red", "color.diff.newMoved=bold cyan",
    "color.diff.oldMoved=bold blue", "color.diff.newMovedAlternative=bold yellow",
    "color.diff.oldMovedAlternative=bold magenta", "diff.submodule=short",
    "diff.renames=false", f"core.attributesFile={os.devnull}", "attr.tree=4b825dc642cb6eb9a060e54bf8d69288fbee4904",
)
_DIFF = (
    "diff-tree", "-r", "--root", "--no-commit-id", "--no-ext-diff", "--no-textconv",
    "--no-renames", "--ignore-submodules=none", "--ws-error-highlight=none",
    "--diff-algorithm=myers", "--src-prefix=a/", "--dst-prefix=b/",
)
_MOVED = ("--color=always", "--color-moved=zebra", "--color-moved-ws=allow-indentation-change")
_SGR = re.compile(rb"\x1b\[([0-9;]*)m")


# A hook inherits GIT_DIR, GIT_INDEX_FILE and the pushing git's -c settings; none may steer a count.
_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_ATTR_NOSYSTEM": "1"}


@contextmanager
def _scratch() -> Iterator[Path]:
    """A directory under the session scratch directory (standards: scratch lifecycle), removed on exit."""
    base, session = Path(tempfile.gettempdir()), False
    for harness, variable in (("claude", "CLAUDE_CODE_SESSION_ID"), ("codex", "CODEX_THREAD_ID")):
        if os.environ.get(variable):
            base, session = base / f"{harness}-{os.environ[variable]}", True
            break
    base.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="atlas-review-", dir=base) as name:
            yield Path(name)
    finally:
        if session:
            with suppress(OSError):  # another run may still hold the session directory
                base.rmdir()


def _git(root: Path, *args: str, bare: Path | None = None, stdin: bytes = b"") -> bytes:
    """Run git in `root`, or in `bare`, the empty repository `_empty_repository` made over its objects."""
    config = [part for item in _CONFIG for part in ("-c", item)]
    where = ["-C", str(root)] if bare is None else ["--git-dir", str(bare)]
    return subprocess.run(["git", *where, "--no-replace-objects", *config, *args], input=stdin,
                          capture_output=True, check=True, env=_ENV).stdout


@contextmanager
def _empty_repository(root: Path) -> Iterator[Path]:
    """A bare repository with no refs and no attributes that borrows `root`'s objects, to run diffs in."""
    objects = _git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
    with _scratch() as path:
        subprocess.run(["git", "init", "-q", "--bare", str(path)], check=True, capture_output=True, env=_ENV)
        (path / "objects" / "info" / "alternates").write_text(objects + "\n", encoding="utf-8", newline="\n")
        yield path


def _words(root: Path, *args: str) -> list[str]:
    return _git(root, *args).decode().split()


def _sections(patch: bytes, parents: int) -> list[int]:
    """Changed lines of each file section of a patch, in order.

    A hunk line always begins with a marker column, so only git's own lines
    begin `diff` or `@@`; one parent counts what git colored as plain added or
    removed text (moved lines carry other slots), a combined diff any marked column.
    A binary file has no hunk and counts none.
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


def _per_path(root: Path, bare: Path, revs: tuple[str, ...], parents: int) -> dict[bytes, int]:
    """Changed lines per path between `revs` (a commit, or two trees)."""
    merge = ["--cc"] if parents > 1 else []
    raw = _git(root, *_DIFF, *merge, "--raw", "-z", *revs).split(b"\0")
    paths, kinds = raw[1:-1:2], raw[0:-1:2]
    # A partial clone fetches a blob when first read, which the empty repository below cannot.
    # Gitlinks (mode 160000) name commits in member repositories, which no fetch from here supplies.
    wanted = {oid for f in (kind.lstrip(b":").split() for kind in kinds)
              for mode, oid in zip(f[:len(f) // 2], f[len(f) // 2:-1]) if mode != b"160000" and oid.strip(b"0")}
    subprocess.run(["git", "-C", str(root), "cat-file", "--batch"], input=b"\n".join(sorted(wanted)) + b"\n",
                   stdout=subprocess.DEVNULL, check=True, env=_ENV)
    if parents > 1:  # a combined diff keeps no file order worth trusting: one diff per path
        return {p: sum(_sections(_git(root, "--literal-pathspecs", *_DIFF, "--cc", "-p", *revs, "--", p.decode(
            "utf-8", "surrogateescape"), bare=bare), parents)) for p in paths}
    owners = [p for p, kind in zip(paths, kinds) for _ in range(1 + kind.endswith(b"T"))]
    sections = _sections(_git(root, *_DIFF, "-p", *_MOVED, *revs, bare=bare), 1)
    if len(sections) != len(owners):
        raise RuntimeError("the patch and the file list name different numbers of files")
    per_path = dict.fromkeys(paths, 0)
    for owner, lines in zip(owners, sections):
        per_path[owner] += lines
    return per_path


def _generated(root: Path, bare: Path, source: str, paths: list[bytes]) -> set[bytes]:
    """Paths the attributes of tree `source` mark generated, ignoring every other attribute file."""
    if not source or not paths:
        return set()
    for entry in _git(root, "ls-tree", "-r", "-z", source).split(b"\0")[:-1]:
        meta, name = entry.split(b"\t", 1)
        if name.rsplit(b"/", 1)[-1] == b".gitattributes":
            _git(root, "cat-file", "blob", meta.split()[2].decode())
    listing = _git(root, "check-attr", "--source", source, "-z", "linguist-generated", "--stdin", bare=bare,
                   stdin=b"\0".join(paths) + b"\0").split(b"\0")
    return {listing[i] for i in range(0, len(listing) - 2, 3) if listing[i + 2] in (b"set", b"true")}


def _lines(root: Path, bare: Path, source: str, *revs: str, parents: int = 1) -> int:
    per_path = _per_path(root, bare, revs, parents)
    if per_path and all(p in {b"backlog.md", b"checklist.md", b"gap_audit.md"}
                        or (p.startswith(b"backlog/") and p.endswith(b".md")) for p in per_path):
        return 0
    generated = _generated(root, bare, source, list(per_path))
    return sum(n for p, n in per_path.items() if not (
        p.rsplit(b"/", 1)[-1].endswith(b".lock") or p.rsplit(b"/", 1)[-1] in LOCKFILE_NAMES
        or p.endswith((b".snap", b".snap.new")) or p in generated))


def _transform(root: Path, rev: str) -> bool:
    """Whether `rev` is a non-merge commit with a `Transform:` trailer: a merge is never exempt."""
    if len(_words(root, "rev-list", "--parents", "-n", "1", rev)) > 2:
        return False
    return bool(_git(root, "log", "-1", "--format=%(trailers:key=Transform,valueonly)", rev).strip())


def _runs(root: Path, bare: Path, source: str, chain: list[str], exempt: set[str]) -> int:
    """Changed lines of a first-parent `chain`: each run of commits between exempt commits and merges from `source`."""
    total, anchor, end = 0, _words(root, "rev-parse", f"{chain[0]}^")[0], None
    for commit in chain:
        parents = _words(root, "rev-list", "--parents", "-n", "1", commit)[1:]
        merged = commit not in exempt and len(parents) == 2 and not _words(root, "rev-list", parents[1], f"^{source}")
        if commit in exempt or merged:
            total += _lines(root, bare, source, anchor, end) if end else 0
            total += _lines(root, bare, source, commit, parents=2) if merged else 0
            anchor, end = commit, None
        else:
            end = commit
    return total + (_lines(root, bare, source, anchor, end) if end else 0)


def review_failures(root: Path, rev: str, base: str = "", default: str = "", scope: str = "commits",
                    ref: str = "", labels: tuple[str, ...] | None = None, notes: list[str] | None = None,
                    budget: int | None = None) -> list[str]:
    """The commits (`scope="commits"`) or the pull request (`"pr"`) over `budget`.

    `labels` is the pull request's label set, `None` where no label source exists; `notes` collects
    what a caller should see besides failures.
    """
    if budget is None:
        budget = (COMMIT_LIMIT if scope == "commits" else PR_REVIEW_TARGET) - 1
    if scope == "commits" and ref.removeprefix("refs/heads/").startswith("rescue/"):
        return []
    tip = _words(root, "rev-parse", "--verify", f"{rev}^{{commit}}")[0]
    source = _words(root, "rev-parse", "--verify", f"{default}^{{commit}}")[0] if default else ""
    commits = _words(root, "rev-list", tip, *(f"^{r}" for r in (base, source) if r))
    exempting = EXEMPT_LABEL in (labels or ()) or (scope == "commits" and labels is None)
    line = _words(root, "rev-list", "--first-parent", tip, *(f"^{r}" for r in (base, source) if r))
    exempt = {c for c in line if exempting and _transform(root, c)}
    with _empty_repository(root) as bare:
        if scope == "commits":
            if exempt and labels is None and notes is not None:
                notes.append(f"{len(exempt)} commit(s) exempt on the Transform trailer alone; "
                             f"a pull request needs the {EXEMPT_LABEL} label too")
            parents = {c: len(_words(root, "rev-list", "--parents", "-n", "1", c)) - 1 for c in commits if c not in exempt}
            counted = {c: _lines(root, bare, source, c, parents=n) for c, n in parents.items()}
            return [f"{c[:10]}: {n} changed lines" for c, n in counted.items() if n > budget]
        if exempt:
            total = _runs(root, bare, source, line[::-1], exempt)
        else:
            total = _lines(root, bare, source, _words(root, "merge-base", source, tip)[0], tip) if line else 0
    return [f"pull request: {total} changed lines"] if total > budget else []


def _physical_lines(root: Path, blob: bytes) -> int:
    text = _git(root, "cat-file", "blob", blob.decode("ascii"))
    return text.count(b"\n") + int(bool(text) and not text.endswith(b"\n"))


def _has_shebang(root: Path, blob: bytes) -> bool:
    """Inspect at most two bytes with a bounded wait, including on Windows."""
    command = ["git", "-C", str(root), "--no-replace-objects", "cat-file", "blob", blob.decode("ascii")]
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_ENV, bufsize=0)
    assert child.stdout is not None
    result = []
    def read_prefix() -> None:
        prefix = b""
        while len(prefix) < 2:
            chunk = child.stdout.read(2 - len(prefix))
            if not chunk:
                break
            prefix += chunk
        result.append(prefix)
    reader = threading.Thread(target=read_prefix, daemon=True)
    try:
        reader.start()
        reader.join(30)
        if not result:
            raise RuntimeError("cannot inspect committed source prefix")
        if (child.wait(timeout=10) if len(result[0]) < 2 else child.poll()) not in (None, 0):
            raise RuntimeError("cannot inspect committed source prefix")
        return result[0] == b"#!"
    finally:
        status = child.poll()
        if status is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
        reader.join(5)
        if reader.is_alive():
            raise RuntimeError("source prefix reader did not retire")
        child.stdout.close()
        if status not in (None, 0):
            raise RuntimeError("cannot inspect committed source prefix")


def _source_path(root: Path, path: bytes, blob: bytes) -> bool:
    name = path.lower().rsplit(b"/", 1)[-1]
    if (os.path.splitext(name)[1] in SOURCE_SUFFIXES or name in BUILD_NAMES
            or name.startswith((b"dockerfile.", b"containerfile.", b"makefile."))
            or path.startswith((b".githooks/", b"scripts/git-hooks/"))):
        return True
    # Unknown names and non-executable scripts also use the bounded prefix.
    return _has_shebang(root, blob)


def file_size_failures(root: Path, rev: str, base: str = "", default: str = "") -> list[str]:
    """Changed regular source paths may not introduce or grow oversized files."""
    tip = _words(root, "rev-parse", "--verify", f"{rev}^{{commit}}")[0]
    source = _words(root, "merge-base", default or base, tip)[0] if default or base else ""
    # Read committed blobs, using an empty tree when no base exists.
    if source:
        raw = _git(root, *_DIFF, "--raw", "-z", source, tip).split(b"\0")
        changes = [(p, *k[1:].split()[:4]) for p, k in zip(raw[1:-1:2], raw[0:-1:2])]
    else:
        changes = []
        for item in _git(root, "ls-tree", "-r", "-z", tip).split(b"\0")[:-1]:
            meta, path = item.split(b"\t", 1)
            mode, _, blob = meta.split()
            changes.append((path, b"000000", mode, b"", blob))
    regular = {b"100644", b"100755"}
    selected = [(p, old_mode, new_mode, old, new) for p, old_mode, new_mode, old, new in changes
                if new_mode in regular]
    if not selected:
        return []
    with _empty_repository(root) as bare:
        generated = _generated(root, bare, source, [p for p, *_ in selected])
    failures = []
    for path, old_mode, _, old, new in selected:
        if path in generated or not _source_path(root, path, new):
            continue
        count = _physical_lines(root, new)
        if count < SOURCE_FILE_LIMIT:
            continue
        previous = _physical_lines(root, old) if old_mode in regular else 0
        if count > max(previous, SOURCE_FILE_LIMIT - 1):
            failures.append(f"{os.fsdecode(path)!r}: {previous} -> {count} physical source lines "
                            f"(new files <{SOURCE_FILE_LIMIT}; existing debt may not grow)")
    return failures


def _default_budget(root: Path, default: str, scope: str) -> int | None:
    shown = subprocess.run(["git", "-C", str(root), "show", f"{default}:scripts/atlas-review-budget.py"],
                           capture_output=True, env=_ENV)
    name = b"COMMIT_LIMIT" if scope == "commits" else b"PR_REVIEW_TARGET"
    found = re.search(rb"^" + name + rb" = (\d+)$", shown.stdout, re.M)
    if found:
        return int(found.group(1))
    legacy = re.search(rb"^REVIEW_BUDGET = (\d+)$", shown.stdout, re.M)
    return int(legacy.group(1)) + 1 if legacy else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--rev", required=True)
    parser.add_argument("--base", default="", help="remote tip the push extends")
    parser.add_argument("--default", default="", help="fetched default branch")
    parser.add_argument("--scope", choices=["commits", "pr"], default="commits")
    parser.add_argument("--ref", default="", help="pushed branch; a `rescue/` push is skipped")
    parser.add_argument("--labels", help="the pull request's labels, comma-separated; omit with no label source")
    args = parser.parse_args()
    if args.scope == "pr" and not args.default:
        parser.error("--scope pr needs --default")
    labels = None if args.labels is None else tuple(filter(None, args.labels.split(",")))
    notes: list[str] = []
    try:
        failures = review_failures(args.root.resolve(), args.rev, args.base, args.default, args.scope, args.ref,
                                   labels, notes)
        # Hooks retain the historical rescue convention; PRs never bypass sizing.
        rescue = args.scope == "commits" and args.ref.removeprefix("refs/heads/").startswith("rescue/")
        files = [] if rescue else file_size_failures(args.root.resolve(), args.rev, args.base, args.default)
    except (subprocess.SubprocessError, RuntimeError) as error:
        print(f"review-budget: cannot count {args.rev}: {getattr(error, 'stderr', b'') or error}", file=sys.stderr)
        return 2
    limit = COMMIT_LIMIT if args.scope == "commits" else PR_REVIEW_TARGET
    inherited = _default_budget(args.root, args.default, args.scope) if args.default else None
    if inherited not in (None, limit):
        print(f"review-budget: this copy's exclusive limit is {limit}; the default branch's is {inherited}",
              file=sys.stderr)
    for note in notes:
        print(f"review-budget: {note}", file=sys.stderr)
    for line in files:
        print(f"review-budget: FAIL {line}")
    for line in failures:
        if args.scope == "pr":
            print(f"review-budget: ADVISORY {line}; review target <{PR_REVIEW_TARGET}, "
                  "split into coherent PRs when practical")
        else:
            print(f"review-budget: FAIL {line}; commit limit <{COMMIT_LIMIT}")
    return 1 if files or (failures and args.scope == "commits") else 0


if __name__ == "__main__":
    sys.exit(main())
