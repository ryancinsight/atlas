#!/usr/bin/env python3
"""Check the Atlas board for duplicate item ids.

Why: a board id is an anchor. Repo ADRs cite items as
`backlog.md#atlas-arch-010`, commits cite them in `Refs:` trailers, and
agents claim work by id. When two different items share one id, every
inbound reference becomes ambiguous and the claim protocol silently
breaks -- two agents can hold "the same" item and touch unrelated code.

This happened seven times before anyone noticed, once because this agent
filed an item without checking the id was free. Duplicate ids are cheap
to detect and expensive to unpick later, so detect them.

    python scripts/atlas-board-lint.py
    python scripts/atlas-board-lint.py --file checklist.md

Exit status is nonzero when any id is used twice, when two items share an
anchor, when an item's status is outside {todo, blocked} or its priority
outside the roadmap's closed triage set, or when a line carries a control
character. A missing status, anchor, or priority is a conformance count, not
a failure here. A milestone ladder block (`## M-1.0`, `M-<slug>`) is a
roadmap record and is never an item.

`--file` lints the given board and reports on the repository holding it,
never the stack root's own; the root's `backlog.md` is the default.

A bare commit hash cited in a board, item file, ADR, or changelog that no
repository in the stack can resolve is reported here and counted per member
by the conformance scan (`unresolved_references`): an identifier is copied
from command output, never typed, and a fabricated one is an escaped defect.
The count resolves against the history of the root and every registered
member, so it is gated only where all of those stores are present
(`incomplete_stores`); a member's own pull-request check reports it instead.

Why the reference check: items cite other items ("follow-ups filed
below", "see ATLAS-XYZ") and those references rot silently - two real
incidents sent work chasing ids that were never filed. A reference is
dangling when its exact id appears as prose in either board but no
heading defines it. Non-ATLAS tokens (crate names, ISSUE-220) are
ignored.

Per-item-file layout (`backlog.md` + `backlog/<anchor>.md`,
`atlas-board-index.py`): past the per-item-file migration, a board's items
live one-per-file under a sibling `backlog/` directory and `backlog.md`
itself carries only the generated index (no `## ` headings to scan). Every
check here generalizes to that layout by treating each `backlog/*.md` file
the way it previously treated one heading's slice of a single big file --
`control_characters` takes one path and works unchanged when pointed at an
item file; `collisions_across`, `next_free_across`, `_defined_ids` and
`dangling_refs` take a *list* of paths, so the item files simply join it.
`main` scans `backlog.md` and every `backlog/*.md` together, never one set
in place of the other: a board mid-migration, or one whose `backlog/`
directory holds only `milestones.md`, still carries inline items whose ids
must stay unique and whose numbers `--next` must not reissue.
"""

from __future__ import annotations

import argparse
import glob
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time
import tomllib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from atlas_board_items import (  # noqa: E402
    ANCHOR_INLINE,
    LADDER_HEADING,
    MILESTONE_LADDER_FILE,
    expand_board_lines,
    extract_anchor,
    split_title_status,
)
from atlas_stack import registered_member_names  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Historical boards attach an item's original specification as a second
# heading under the SAME id (`## ATLAS-DMRI-IO-001 original specification`).
# The id still resolves to exactly one item, so that appendix is not an
# anchor collision - and per ATLAS-BOARD-CLOSURE-CANON-001, historical
# closure markers are being canonicalized, not renumbered. Anything after
# the id matching this suffix marks an appendix of the item defined above it.
APPENDIX_SUFFIX = re.compile(
    r"^\s+(original\s+specification)\s*$", re.IGNORECASE
)

# C0 controls and DEL, less LF and CR. A Windows path written into a
# non-raw string has its escapes interpreted -- `D:\atlas` becomes BEL and
# `tlas`, `\target` a TAB -- and eight such spans reached the board across
# two authors' merged commits (ATLAS-BOARD-CONTROL-CHARACTERS-2026-09-18),
# because nothing read the board for them. TAB is included: the boards
# indent with spaces, so a TAB is always an interpreted `\t`.
CONTROL = re.compile(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f]")


def control_characters(path: pathlib.Path) -> list[tuple[int, str]]:
    """Return (line number, escaped line excerpt) for every line holding a
    control character, reading bytes so no decoder normalizes them away."""
    found = []
    text = path.read_bytes().decode("utf-8", errors="replace")
    for lineno, line in enumerate(text.split("\n"), start=1):
        body = line[:-1] if line.endswith("\r") else line
        if CONTROL.search(body):
            found.append((lineno, body.encode("unicode_escape").decode("ascii")[:120]))
    return found


def collisions_across(
    paths: list[pathlib.Path],
) -> dict[str, list[tuple[pathlib.Path, int, str]]]:
    """Map each duplicated id to its (path, line number, title) occurrences
    across `paths`.

    The duplicate-id gate must see every heading form the reference check
    sees. `_defined_ids` treats a level-2 or level-3 heading as a definition
    regardless of separator (the board carries em-dash, hyphen, and
    mojibakeed separators), but the gate once matched only the em-dash
    level-2 form, so a duplicate id defined via a hyphen or level-3 heading
    escaped the hard gate — the anchor ambiguity the gate exists to prevent.
    Read the item-id grammar itself (`HEADING_ID`), not the `ATLAS-` prefix:
    a member board's items are named after the member
    (`ATHENA-GITCONFIG-20261113`, `KWAVERS-CI-PIPELINE-001`), and an id that
    heads two entries there is ambiguous in exactly the same way. A prose
    heading cannot match, because the grammar is all-caps hyphenated segments.

    A heading carrying the `original specification` appendix suffix is the
    same item's archived spec, not a second item: it never collides.

    Under the per-item-file layout (`atlas-board-index.py`) an id is
    defined by exactly one `backlog/<anchor>.md` file's heading, so a
    genuine collision is now two *files* (or a file and a checklist.md
    heading) claiming the same id rather than two headings inside one
    file -- the source path travels with each occurrence so a report can
    name which files collide.
    """
    seen: dict[str, list[tuple[pathlib.Path, int, str]]] = {}
    for path in paths:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, 1):
                m = HEADING_ID.match(line.rstrip("\r\n"))
                if not m:
                    continue
                # Trailing separators vary by era (em dash, hyphen, U+FFFD);
                # the id ends at the first character outside [A-Z0-9-].
                item_id = m.group(1).rstrip("-")
                if APPENDIX_SUFFIX.search(line.rstrip("\r\n")[m.end(1):]):
                    continue
                seen.setdefault(item_id, []).append((path, lineno, line.strip()))
    return {k: v for k, v in seen.items() if len(v) > 1}


def next_free_across(paths: list[pathlib.Path], prefix: str) -> str:
    """Suggest the lowest unused numeric id for a prefix, e.g. ATLAS-ARCH,
    across several files (the per-item-file layout's ids are scattered one
    per `backlog/<anchor>.md` file)."""
    used: set[int] = set()
    for path in paths:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = HEADING_ID.match(line.rstrip("\r\n"))
                if not m:
                    continue
                item_id = m.group(1).rstrip("-")
                if item_id.startswith(prefix + "-"):
                    tail = item_id[len(prefix) + 1:]
                    if tail.isdigit():
                        used.add(int(tail))
    n = 1
    while n in used:
        n += 1
    return f"{prefix}-{n:03d}"


REF_PATTERN = re.compile(r"\bATLAS-[A-Z0-9]+(?:-[A-Z0-9]+)*\b")
# The item-id grammar every board heading uses: a capitalized family prefix
# followed by hyphen-separated all-caps segments (`ATLAS-ARCH-008`,
# `ATHENA-GITCONFIG-20261113`). Member boards do not use the `ATLAS-` prefix,
# so the duplicate-id gate and the `--next` suggestions read this grammar.
ID_BODY = r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+"
HEADING_ID = re.compile(rf"^#{{2,3}}\s+({ID_BODY})")
# `ATLAS-`-only heading match: the dangling-reference gate reads Atlas ids by
# design (`REF_PATTERN`), so its definitions and its live-item boundaries keep
# this narrower surface.
HEADING_ANY = re.compile(r"^#{2,3}\s+(ATLAS-[A-Z0-9-]+)")


def _defined_ids(boards: list[pathlib.Path]) -> set[str]:
    """Every item id defined by a level-2/3 heading across the boards."""
    defined: set[str] = set()
    for board in boards:
        with board.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = HEADING_ANY.match(line.rstrip("\r\n"))
                if m:
                    # Trailing separators vary (em dash, colon); the id ends
                    # at the first character outside [A-Z0-9-].
                    defined.add(m.group(1).rstrip("-"))
    return defined


# Closure is carried in the heading on this board:
# `## ATLAS-ID - title [class] - closed 2026-08-23`.
# The board separates title from state with an em dash; historical
# round-trips replaced some of them with U+FFFD replacement characters
# (mojibake - tracked as its own cleanup item). Match any of the three.
HEADING_CLOSED = re.compile(
    "[\u2014\ufffd-]\\s*(closed|superseded|withdrawn)\\b", re.IGNORECASE
)


def _active_blocks(lines: list[str]) -> list[tuple[int, int]]:
    """(start, end) spans of items whose heading does not mark them closed.

    Closed items are an archive: their prose cites historical context and
    linting it buries signal. Only live items' references are actionable.
    Headings without a closure marker count as active - fail-open keeps new
    items linted from day one.
    """
    starts = [
        i
        for i, line in enumerate(lines)
        if HEADING_ANY.match(line.rstrip("\r\n"))
    ]
    bounds: list[tuple[int, int]] = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        if HEADING_CLOSED.search(lines[start]):
            continue
        bounds.append((start, end))
    return bounds


def dangling_refs(
    boards: list[pathlib.Path],
    defined: set[str],
) -> dict[str, list[tuple[str, int]]]:
    """ATLAS-* ids referenced by a *live* item but never defined by a heading.

    References inside closed items are archive prose and skipped; ids that
    are prefixes of defined ids ("MOI-AUDIT" for "MOI-AUDIT-SEC-001") count
    as family mentions, not dangling.
    """
    found: dict[str, list[tuple[str, int]]] = {}
    prefixes = {i.rsplit("-", 1)[0] for i in defined} | {
        i.split("-", 1)[0] for i in defined
    }
    for board in boards:
        lines = board.read_text(encoding="utf-8", errors="replace").splitlines()
        for start, end in _active_blocks(lines):
            for offset, line in enumerate(lines[start:end]):
                if HEADING_ANY.match(line.rstrip("\r\n")):
                    continue
                for ref in REF_PATTERN.findall(line):
                    if ref in defined or ref in prefixes:
                        continue
                    found.setdefault(ref, []).append((board.name, start + offset + 1))
    return found


def _item_files(board: pathlib.Path) -> list[pathlib.Path]:
    """`backlog/*.md` beside `board`, or [] when it is not that layout."""
    item_dir = board.parent / "backlog"
    if board.name != "backlog.md" or not item_dir.is_dir():
        return []
    return sorted(item_dir.glob("*.md"))


# A commit hash in a board, ADR, or changelog is an identifier looked up,
# never typed: an agent completed a hash-shaped slot with hash-shaped noise,
# then narrated "I fabricated that hash" and continued, and nothing measured
# the result. A bare hex run of 7-40 characters carrying at least one digit
# and one letter is a citation to resolve: every English word is digit-free,
# an all-digit run is a hosted run or job id (11 digits, resolved by the
# hosting API rather than an object store), and a real abbreviation lacks
# one class with probability (6/16)^7 + (10/16)^7. Runs preceded by `/`,
# `-`, `.`, `_`, or an alphanumeric are not citations: URLs
# (`commit/<sha>`, the link checker's domain), cargo metadata suffixes
# (`crate-<hash>`), and identifiers.
HASH_PATTERN = re.compile(
    r"(?<![0-9A-Za-z_/.\-])(?=[0-9a-f]*[0-9])(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}"
    r"(?![0-9A-Za-z_\-])"
)
REFERENCE_BOARDS = ("backlog.md", "checklist.md", "gap_audit.md", "changelog.md")


def _is_git_checkout(path: pathlib.Path) -> bool:
    marker = path / ".git"
    return marker.is_dir() or marker.is_file()


def object_stores(root: pathlib.Path) -> list[pathlib.Path]:
    """Every git checkout whose objects a hash may name: the root and its members.

    A member board cites meta commits and the meta board cites member commits,
    so a hash resolves against the whole stack, not the repository that
    cites it. An archived snapshot has no object store and is skipped.
    """
    stores = [root] if _is_git_checkout(root) else []
    members = root / "repos"
    if members.is_dir():
        stores.extend(
            p for p in sorted(members.iterdir()) if p.is_dir() and _is_git_checkout(p)
        )
    return stores


def _git_common_dir(store: pathlib.Path) -> pathlib.Path | None:
    """The directory holding `store`'s object database and `shallow` marker.

    A plain checkout's `.git` is that directory; a submodule's or linked
    worktree's `.git` is a file naming its own git directory, which names the
    shared one in `commondir`. `None` when `store` has no `.git` or its
    `.git` leads to no object database. Read from the files, not through
    `git`: the stack check runs on every push, and one process per member is
    its cost.
    """
    marker = store / ".git"
    try:
        if marker.is_dir():
            common = marker
        else:
            pointer = marker.read_text(encoding="utf-8", errors="replace").strip()
            git_dir = (store / pointer.removeprefix("gitdir:").strip()).resolve()
            shared = git_dir / "commondir"
            common = git_dir if not shared.is_file() else (
                git_dir / shared.read_text(encoding="utf-8", errors="replace").strip()
            ).resolve()
    except OSError:
        return None
    return common if (common / "objects").is_dir() else None


def _lacks_full_history(store: pathlib.Path) -> bool:
    """Whether `store` is absent or holds a truncated history (`git clone --depth`)."""
    common = _git_common_dir(store)
    return common is None or (common / "shallow").is_file()


def incomplete_stores(root: pathlib.Path) -> list[str]:
    """The stack stores a stack-wide hash resolution lacks, by name.

    `unresolved_references` resolves a cited hash against the root and every
    registered member, since a member board cites other members' commits, so
    it is the stack's count only when all of them are present with full
    history. A member's pull-request checkout has its own history and a depth-1
    root: fetching more of its own history cannot supply the other members'.
    An empty answer means the count is the stack's.
    """
    missing = [root.name] if _lacks_full_history(root) else []
    for name in sorted(registered_member_names(root)):
        if _lacks_full_history(root / "repos" / name):
            missing.append(f"repos/{name}")
    return missing


def reference_artifacts(repo: pathlib.Path) -> list[pathlib.Path]:
    """The files whose cited hashes are checked: boards, item files, ADRs, changelog."""
    found: list[pathlib.Path] = []
    if repo.is_dir():
        found.extend(
            p for p in sorted(repo.iterdir())
            if p.is_file() and p.name.lower() in REFERENCE_BOARDS
        )
    for sub in ("backlog", "docs/adr"):
        d = repo / sub
        if d.is_dir():
            found.extend(sorted(p for p in d.glob("*.md") if p.is_file()))
    return found


def cited_hashes(paths: list[pathlib.Path]) -> dict[str, list[tuple[str, int]]]:
    """Every bare hash token with the (file name, line) sites that cite it."""
    found: dict[str, list[tuple[str, int]]] = {}
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for token in HASH_PATTERN.findall(line):
                found.setdefault(token, []).append((path.name, lineno))
    return found


_REACHABLE_INDEX: dict[tuple[pathlib.Path, ...], dict[str, frozenset[str]]] = {}

# The refs a cited hash resolves through: each store's default branch and its
# tags. Both only grow, so a count resolved against them changes only when a
# citation does. Any other branch is working state that a rebase merge or a
# stale-branch sweep deletes: resolved through every origin branch, atlas's
# `<meta>` count rose 119 -> 126 in seven hours on 2026-09-23 with no board
# edit, and on 2026-09-24 a helios sweep orphaned `e66a16afcd7` and failed
# every `main` conformance run until the item was re-cited. A branch-only
# hash now fails the push that writes it.
REMOTE_DEFAULT_REFS = ("refs/remotes/origin/main", "refs/remotes/origin/master")
LOCAL_DEFAULT_REFS = ("refs/heads/main", "refs/heads/master")


def _landed_refs(store: pathlib.Path, names: list[str]) -> list[str]:
    """The default branch and the tags of `store`, among its ref `names`.

    The default is what `refs/remotes/origin/HEAD` names; a store without that
    symref (`actions/checkout` does not write it) falls back to origin's
    `main`, then `master`. A store with no origin refs at all (a fixture or an
    archival checkout) answers with its local `main` or `master`. A store with
    origin refs but none of those defaults raises: skipping it would count
    every citation into it as unresolved and blame whichever push ran next.
    """
    import subprocess
    head = subprocess.run(
        ["git", "-C", str(store), "symbolic-ref", "-q", "refs/remotes/origin/HEAD"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False,
    ).stdout.strip()
    candidates = [head, *REMOTE_DEFAULT_REFS] if head else list(REMOTE_DEFAULT_REFS)
    has_origin = any(n.startswith("refs/remotes/origin/") for n in names)
    if not has_origin:
        candidates.extend(LOCAL_DEFAULT_REFS)
    default = next((c for c in candidates if c in names), None)
    if default is None and has_origin:
        raise RuntimeError(
            f"{store.name}: origin refs name no default branch "
            "(set it with `git remote set-head origin --auto`)"
        )
    tags = [n for n in names if n.startswith("refs/tags/")]
    return ([default] if default else []) + tags


def _reachable_index(stores: list[pathlib.Path]) -> dict[str, frozenset[str]]:
    """Map 7-char hash prefixes to the landed shas they abbreviate.

    Per store, enumerate refs (`for-each-ref --format=%(refname)` with no
    pattern, safe across git versions), select the default branch and tags
    (`_landed_refs`), and collect the commits they reach. A 40-char sha enters
    the bucket of its first 7 chars. Every process has its own index, cached
    per store list so a stack-wide scan walks the landed history once and each
    member's token set resolves against it.
    """
    import subprocess
    key = tuple(stores)
    cached = _REACHABLE_INDEX.get(key)
    if cached is not None:
        return cached
    buckets: dict[str, set[str]] = {}
    for store in stores:
        proc = subprocess.run(
            ["git", "-C", str(store), "for-each-ref", "--format=%(refname)"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"{store.name}: cannot list refs: {proc.stderr.strip()}")
        names = _landed_refs(store, proc.stdout.splitlines())
        if not names:
            continue
        listed = subprocess.run(
            ["git", "-C", str(store), "rev-list", *names, "--"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            check=False,
        )
        if listed.returncode != 0:
            raise RuntimeError(
                f"{store.name}: cannot walk landed history: {listed.stderr.strip()}"
            )
        full = (n for n in listed.stdout.splitlines() if re.fullmatch(r"[0-9a-f]{40}", n))
        for n in full:
            buckets.setdefault(n[:7], set()).add(n)
    index = {prefix: frozenset(full) for prefix, full in buckets.items()}
    _REACHABLE_INDEX[key] = index
    return index


def resolve_hashes(tokens: set[str], stores: list[pathlib.Path]) -> set[str]:
    """The subset of `tokens` naming a landed commit in any of `stores`.

    A token resolves when its 7-char prefix has a full sha in `_reachable_index`
    whose own first chars match the token -- git's own abbreviation contract,
    where `ambiguous` still names real objects. The rule is reachability from
    landed refs, not store contents, so the resolution does not depend on what
    a working tree happens to have materialized or which branches exist.
    """
    index = _reachable_index(stores)
    return {
        t for t in tokens
        if any(full.startswith(t) for full in index.get(t[:7], frozenset()))
    }


def unresolved_hashes(
    paths: list[pathlib.Path], stores: list[pathlib.Path]
) -> dict[str, list[tuple[str, int]]]:
    """Cited hashes no store's landed history reaches, with their citing sites."""
    cited = cited_hashes(paths)
    resolved = resolve_hashes(set(cited), stores)
    return {token: sites for token, sites in cited.items() if token not in resolved}


def count_unresolved(repo: pathlib.Path, stores: list[pathlib.Path]) -> int:
    """Citation sites of unresolvable hashes in `repo`'s reference artifacts.

    Sites, not distinct tokens: the conformance ratchet counts what one
    correction removes, and a hash cited three times is three corrections.
    """
    return sum(
        len(sites) for sites in unresolved_hashes(reference_artifacts(repo), stores).values()
    )


# Board schema (prompt.yaml context_and_memory: Boards). The default-branch
# board holds only `todo` and `blocked`; claimed, in review, and done are
# hosting facts, so any other status word is a second home that drifts (a
# stack census found 97 `done` items beside 48 `todo`, one member holding 60
# of 81). Every item carries an anchor and a `priority:`, and checklist.md is
# retired into item blocks. Each defect is a count the conformance ratchet
# holds non-increasing per member, so boards convert at first touch instead
# of blocking every push at once. A present value outside its closed set
# (`schema_violations`) also fails the lint run, since no conversion makes a
# wrong value right; a missing field stays a count.
BOARD_STATUSES = frozenset({"todo", "blocked"})
ITEM_HEADING = re.compile(rf"^#{{2,3}}\s+({ID_BODY})(.*)$")
STATUS_LINE = re.compile(r"(?i)^\s*[-*]?\s*[*_]*status[*_]*\s*[:=]\s*[*_`]*\s*([a-z][a-z-]*)")
# A priority is a field of its own line or of a `;`-separated field line
# (`- Status: todo; priority: tightening; needs: none`, the form every metis
# item uses); reading only the first form counted metis's prioritized items
# as unprioritized.
PRIORITY_LINE = re.compile(
    r"(?i)^\s*[-*]?\s*(?:[^;\n]*;)*\s*[*_`]*priority[*_`]*\s*[:=]\s*[*_`]*\s*([a-z0-9-]*)"
)
# A milestone assignment takes the same two placement forms as `priority:` --
# its own field line or a `;`-separated one -- plus the bold
# `**Milestone:** M-x` label a member's ladder used. The value is the ladder's
# own free-form `M-<slug>` id, so unlike `priority:` there is no closed set to
# validate it against; only its presence is counted.
MILESTONE_LINE = re.compile(
    r"(?i)^\s*[-*]?\s*(?:[^;\n]*;)*\s*[*_`]*milestone[*_`]*\s*[:=]\s*[*_`]*\s*[A-Za-z0-9._-]*"
)
# The roadmap's closed triage set (sprint: closed priority order).
BOARD_PRIORITIES = frozenset(
    {"correctness", "architecture", "verification", "feature", "tightening"}
)
BASIS_LINE = re.compile(r"(?i)^\s*[-*]?\s*[*_`]*basis[*_`]*\s*[:=]")
STATUS_WORD = re.compile(r"[A-Za-z][A-Za-z-]*")
AGING_DAYS = 30


def _root_file(repo: pathlib.Path, name: str) -> pathlib.Path | None:
    """`repo`'s root file whose name matches `name` in any case."""
    if not repo.is_dir():
        return None
    return next(
        (p for p in sorted(repo.iterdir()) if p.is_file() and p.name.lower() == name),
        None,
    )


def _status_word(text: str) -> str | None:
    """The status word in a heading's status field, past any `Status:` label."""
    words = [word.lower() for word in STATUS_WORD.findall(text)]
    if words and words[0] == "status":
        words = words[1:]
    return words[0] if words else None


def _items_in(lines: list[str]) -> list[dict]:
    """Items in board text: id, heading line, anchor, status, priority, basis.

    A milestone ladder block is not an item and ends the item above it, so
    its body is never read as that item's fields.
    """
    items: list[dict] = []
    current: dict | None = None
    prev: str | None = None
    for number, line in enumerate(lines, start=1):
        ladder = LADDER_HEADING.match(line) is not None
        match = None if ladder else ITEM_HEADING.match(line)
        if ladder:
            current = None
        elif match:
            tail = ANCHOR_INLINE.sub("", match.group(2))
            split = split_title_status(tail)
            current = {
                "id": match.group(1),
                "line": number,
                "anchor": extract_anchor(line, prev),
                "status": _status_word(split[1]) if split else None,
                "priority": False,
                "priority_value": None,
                "milestone": False,
                "basis": False,
            }
            items.append(current)
        elif current is not None:
            status = STATUS_LINE.match(line)
            if current["status"] is None and status:
                current["status"] = status.group(1).lower()
            priority = PRIORITY_LINE.match(line)
            if priority and current["priority_value"] is None:
                current["priority_value"] = priority.group(1)
            current["priority"] = current["priority"] or priority is not None
            current["milestone"] = current["milestone"] or bool(MILESTONE_LINE.match(line))
            current["basis"] = current["basis"] or bool(BASIS_LINE.match(line))
        if line.strip():
            prev = line
    return items


def board_items(repo: pathlib.Path) -> list[dict]:
    """Items of `repo`'s backlog, the per-item-file layout included."""
    board = _root_file(repo, "backlog.md")
    return _items_in(expand_board_lines(board)) if board is not None else []


def milestone_ladder(repo: pathlib.Path) -> pathlib.Path | None:
    """`repo`'s `backlog/<milestones>.md` ladder, if it carries one.

    The ladder is what makes a `milestone:` assignment meaningful, so the
    absence count is gated on it: a repository with no ladder has nothing to
    assign its items to and counts nothing.
    """
    if not repo.is_dir():
        return None
    backlog = next(
        (p for p in sorted(repo.iterdir()) if p.is_dir() and p.name.lower() == "backlog"),
        None,
    )
    if backlog is None:
        return None
    return next(
        (
            p
            for p in sorted(backlog.iterdir())
            if p.is_file() and p.name.lower() == MILESTONE_LADDER_FILE
        ),
        None,
    )


def board_schema_counts(repo: pathlib.Path) -> dict[str, int]:
    """Schema defects on `repo`'s board, one count per conformance class."""
    items = board_items(repo)
    has_ladder = milestone_ladder(repo) is not None
    return {
        "board_items_outside_status_set": sum(
            1 for item in items if item["status"] not in BOARD_STATUSES
        ),
        "board_items_without_anchor": sum(1 for item in items if item["anchor"] is None),
        "board_items_without_priority": sum(1 for item in items if not item["priority"]),
        "board_items_without_milestone": (
            sum(1 for item in items if not item["milestone"]) if has_ladder else 0
        ),
        "board_checklist_files": int(_root_file(repo, "checklist.md") is not None),
    }


# Milestone ladder (sprint: Roadmap): each class counts the blocks breaking one rule,
# from the board and manifests alone; no tag is read, so `reached` uses the manifest.
LADDER_BOLD = re.compile(r'^(?:<a id="[^"]*"></a>\s*)?\*\*(M-[A-Za-z0-9._-]+)\*\*')
LADDER_ID = re.compile(r"^#{2,3}\s+(M-[A-Za-z0-9._-]+)")
EXIT_LINE = re.compile(r"(?i)^\s*[-*]\s*[*_`]*exits?(?: check)?[*_`]*\s*:(.*)$")
TRIPLE = re.compile(r"(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?(?:\+.*)?$")
FILTER_TOKEN = re.compile(r"\s*(?:(?P<exact>test\(=[^()]+\))|(?P<other>\w+\([^()]*\))|(?P<op>[&|+\-!()]|(?:and|or|not)\b))")
# A SemVer pre-release names its own version: 1.0.0-alpha.1 and 1.0.0 are two
# release targets, so stage milestones on one core triple are not repeats.
PLANNED_VERSION = re.compile(r"(?<![\w.])v?(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]*[0-9A-Za-z])?(?![\w-])")
FIELD_SEPARATOR = re.compile(r"\s+[—-]\s+")
VALUE_OPTIONS = frozenset(
    "-p --package --features -F --profile --test --target --exclude -j --jobs "
    "--manifest-path --test-threads --config-file".split())


def ladder_blocks(repo: pathlib.Path) -> list[dict]:
    """Ladder blocks (`## M-<slug>` heading or bold `**M-<slug>**` line) with version field and exits."""
    blocks: list[dict] = []
    for path in filter(None, (milestone_ladder(repo), _root_file(repo, "backlog.md"))):
        block = None
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            found = LADDER_ID.match(line) if LADDER_HEADING.match(line) else LADDER_BOLD.match(line)
            if found and found.group(1) in {b["id"] for b in blocks}:
                block = None  # a ladder held in two files counts each block once
            elif found:
                field = next((f for f in FIELD_SEPARATOR.split(line[found.end():]) if f.strip()), "")
                block = {"id": found.group(1), "field": field, "exits": []}
                blocks.append(block)
            elif re.match(r"^#{1,3}\s", line):
                block = None
            elif block is not None and (exit_line := EXIT_LINE.match(line)):
                block["exits"] += re.findall(r"`([^`]+)`", exit_line.group(1))
    return blocks


def _bounded(filterset: str) -> bool:
    """True when a nextest filterset can select only tests a `test(=name)` term names.

    Grammar from https://nexte.st/docs/filtersets/reference/: `not`/`!` binds
    tighter than `and`/`&`/`-`, which bind tighter than `or`/`|`/`+`, each left
    to right. An intersection is bounded when either side is, a difference when
    its left side is, a union when every arm is; `not`, `all()`, other predicates
    and non-exact `test()` are not, nor is text that does not parse.
    """
    if not re.fullmatch(f"(?:{FILTER_TOKEN.pattern})*\\s*", filterset):
        return False
    tokens = [(m.lastgroup, m[m.lastgroup]) for m in FILTER_TOKEN.finditer(filterset)]
    at = 0

    def peek() -> str:
        return tokens[at][1] if at < len(tokens) else ""

    def union() -> bool:
        nonlocal at
        bounded = intersection()
        while peek() in ("or", "|", "+"):
            at += 1
            bounded = intersection() and bounded
        return bounded

    def intersection() -> bool:
        nonlocal at
        bounded = unary()
        while peek() in ("and", "&", "-"):
            subtract = peek() == "-"
            at += 1
            right = unary()
            bounded = bounded or (right and not subtract)
        return bounded

    def unary() -> bool:
        nonlocal at
        word = peek()
        at += 1
        if word in ("not", "!"):
            unary()
            return False
        if word == "(":
            inner = union()
            at += 1
            return inner and tokens[at - 1][1] == ")"
        return tokens[at - 1][0] == "exact"

    try:
        return union() and at == len(tokens)
    except IndexError:
        return False


def unscoped_exit(command: str) -> bool:
    """True for a `cargo test`/`cargo nextest run` that is not an exact test.

    Exact is a filterset bounded by `test(=name)` terms (see `_bounded`), or a
    name filter with `--exact`; `--example` and `--bench` runs are scoped.
    """
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    while tokens and (re.fullmatch(r"\w+=.*", tokens[0]) or tokens[0] in ("env", "timeout")):
        del tokens[: 2 if tokens[0] == "timeout" else 1]  # `FOO=1`, `timeout 60`
    if tokens[:1] != ["cargo"]:
        return False
    if tokens[1:2] and tokens[1].startswith("+"):
        del tokens[1]
    if tokens[:2] != ["cargo", "test"] and tokens[:3] != ["cargo", "nextest", "run"]:
        return False
    args = iter(tokens[2:] if tokens[1] == "test" else tokens[3:])
    names, filters, exact = [], [], False
    for arg in args:
        if arg in ("--example", "--bench"):
            return False
        if arg in ("-E", "--filterset"):
            filters.append(next(args, ""))
        elif arg.startswith(("-E=", "--filterset=")):
            filters.append(arg.split("=", 1)[1])
        elif arg == "--exact":
            exact = True
        elif arg in VALUE_OPTIONS:
            next(args, None)
        elif not arg.startswith("-"):
            names.append(arg)
    if filters:
        return not all(map(_bounded, filters))
    return not (names and exact)


def _table(data: object, *keys: str) -> dict:
    """The nested table at `keys` of parsed TOML, or `{}` where any step is not one."""
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def _triple(version: object) -> tuple | None:
    """Major, minor, patch and 1 for a release, 0 for a pre-release, of a version string.

    SemVer 2.0.0 (https://semver.org/, section 11): "When major, minor, and
    patch are equal, a pre-release version has lower precedence than a normal
    version", so the trailing flag orders `1.0.0-rc.1` below `1.0.0`; build
    metadata is ignored (section 10).
    """
    match = TRIPLE.match(version) if isinstance(version, str) else None
    return (*map(int, match.groups()[:3]), int(match[4] is None)) if match else None


def _manifest_versions(repo: pathlib.Path) -> tuple[tuple | None, dict[str, tuple | None]]:
    """The root `[workspace.package]` version and each workspace package's version.

    The set is the root `[package]` plus the root `[workspace] members` globs
    minus `exclude`, in sorted order, read without cargo. A member opening its
    own `[workspace]`, any other manifest and an unreadable one are not in it.
    """

    def manifest(directory: str) -> dict:
        try:
            return tomllib.loads((repo / directory / "Cargo.toml").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def expand(key: str) -> set[str]:
        patterns = workspace.get(key)
        return {os.path.normpath(d) for p in patterns if isinstance(p, str)
                for d in glob.glob(p, root_dir=repo)} if isinstance(patterns, list) else set()

    root = manifest(".")
    workspace = _table(root, "workspace")
    shared = _triple(_table(workspace, "package").get("version"))
    members = sorted(expand("members") - expand("exclude") - {"."})
    packages: dict[str, tuple | None] = {}
    for data in [root, *(m for m in map(manifest, members) if "workspace" not in m)]:
        package = _table(data, "package")
        version = package.get("version")
        if isinstance(package.get("name"), str):
            packages[package["name"]] = shared if isinstance(version, dict) else _triple(version)
    return shared, packages


def ladder_counts(repo: pathlib.Path) -> dict[str, int]:
    """Ladder blocks per broken rule: unscoped exit, unbound, repeated, reached.

    A planned version binds the package named in its field (a token equal to a
    workspace package name), else `[workspace.package]`, else the lone package;
    with none of these it is unbound, and unbound blocks repeat among themselves.
    """
    counts = dict.fromkeys(
        ("ladder_exits_unscoped", "ladder_versions_unbound",
         "ladder_versions_repeated", "ladder_versions_reached"), 0)
    blocks = ladder_blocks(repo)
    if not blocks:
        return counts
    workspace, packages = _manifest_versions(repo)
    seen: set[tuple] = set()
    for block in blocks:
        counts["ladder_exits_unscoped"] += any(map(unscoped_exit, block["exits"]))
        planned = PLANNED_VERSION.search(block["field"])
        if planned is None:
            continue
        version = tuple(map(int, planned.groups()[:3]))
        stage = planned[4] or ""
        named = next((n for n in re.findall(r"[A-Za-z][\w-]*", block["field"]) if n in packages), None)
        if named is not None:
            key, current = named, packages[named] or workspace
        elif workspace is not None:
            key, current = "workspace", workspace
        elif len(packages) == 1:
            key, current = next(iter(packages)), next(iter(packages.values()))
        else:
            key, current = None, None
            counts["ladder_versions_unbound"] += 1
        counts["ladder_versions_repeated"] += (key, version, stage) in seen
        counts["ladder_versions_reached"] += current is not None and current >= (*version, 1)
        seen.add((key, version, stage))
    return counts


def schema_violations(items: list[dict], *, located: bool) -> list[str]:
    """Values a board holds outside their closed sets, and shared anchors.

    These are wrong values, not absences: an item with no status or priority
    is a count the conformance ratchet holds non-increasing, so it stays
    out of this hard gate. `located` adds each item's line, valid only when
    the board is one file (an indexed board's lines are the expanded text).
    """

    def where(item: dict) -> str:
        return f"{item['id']} (line {item['line']})" if located else item["id"]

    found: list[str] = []
    owners: dict[str, list[dict]] = {}
    for item in items:
        if item["anchor"] is not None:
            owners.setdefault(item["anchor"], []).append(item)
        status = item["status"]
        if status is not None and status not in BOARD_STATUSES:
            found.append(
                f'{where(item)}: status "{status}" is outside '
                f"{{{', '.join(sorted(BOARD_STATUSES))}}}"
            )
        value = item["priority_value"]
        if value is not None and value.lower() not in BOARD_PRIORITIES:
            found.append(
                f'{where(item)}: priority "{value}" is outside '
                f"{{{', '.join(sorted(BOARD_PRIORITIES))}}}"
            )
    for anchor, sharing in owners.items():
        if len(sharing) > 1:
            found.append(
                f'anchor "{anchor}" is shared by ' + ", ".join(where(i) for i in sharing)
            )
    return found


def _git_times(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
    ).stdout


def aged_items(repo: pathlib.Path, now: float | None = None) -> list[tuple[str, int]]:
    """Basis-less items no commit has touched in `AGING_DAYS`, oldest first.

    Report-only: an age grows with the clock, not with commits, so it cannot
    sit in the non-increasing ratchet without failing pushes that changed
    nothing. Under the per-item layout an item's age is its file's last
    commit; in a single-file board it is the last commit to its heading line.
    """
    now = time.time() if now is None else now
    board = _root_file(repo, "backlog.md")
    if board is None:
        return []
    touched: list[tuple[str, float]] = []
    files = _item_files(board)
    if files:
        for path in files:
            items = _items_in(path.read_text(encoding="utf-8", errors="replace").splitlines())
            stamp = _git_times(repo, "log", "-1", "--format=%ct", "--", str(path.relative_to(repo))).strip()
            touched += [(item["id"], float(stamp)) for item in items if stamp and not item["basis"]]
    else:
        items = _items_in(board.read_text(encoding="utf-8", errors="replace").splitlines())
        blame = _git_times(repo, "blame", "--line-porcelain", "--", board.name)
        times: dict[int, float] = {}
        line = 0
        for row in blame.splitlines():
            parts = row.split()
            if len(parts) >= 3 and len(parts[0]) == 40 and all(c in "0123456789abcdef" for c in parts[0]):
                line = int(parts[2])
            elif row.startswith("author-time "):
                times[line] = float(parts[1])
        touched += [
            (item["id"], times[item["line"]])
            for item in items
            if item["line"] in times and not item["basis"]
        ]
    aged = [(item_id, int((now - stamp) // 86400)) for item_id, stamp in touched]
    return sorted(
        ((item_id, days) for item_id, days in aged if days > AGING_DAYS),
        key=lambda pair: -pair[1],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", default="backlog.md", help="board file to lint")
    parser.add_argument(
        "--next", metavar="PREFIX",
        help="print the next free id for a prefix (e.g. ATLAS-ARCH) and exit",
    )
    args = parser.parse_args()

    path = ROOT / args.file
    if not path.is_file():
        print(f"no such board file: {path}", file=sys.stderr)
        return 2

    item_files = _item_files(path)
    indexed = bool(item_files) or (path.name == "backlog.md" and (path.parent / "backlog").is_dir())

    # Item headings live in the board file and in every per-item file, and the
    # two coexist: a board mid-migration, or one whose `backlog/` directory
    # holds only `milestones.md`, keeps inline items in `backlog.md`. Each
    # check reads both sets, never one in place of the other.
    id_files = [path, *item_files]

    if args.next:
        print(next_free_across(id_files, args.next.rstrip("-")))
        return 0

    boards = [b for b in (*id_files, path.parent / "checklist.md") if b.is_file()]

    defined = _defined_ids(boards)
    refs = dangling_refs(boards, defined)
    dupes = collisions_across(id_files)

    status = 0
    # Control characters: the index/preamble file itself, plus every item
    # file when the board is in the per-item-file layout.
    control_targets = [(args.file, path)] + [
        (f"backlog/{f.name}", f) for f in item_files
    ]
    total_controls = 0
    for label, target in control_targets:
        controls = control_characters(target)
        if not controls:
            continue
        total_controls += len(controls)
        print(f"{label}: {len(controls)} line(s) carry control characters\n")
        for lineno, excerpt in controls:
            print(f"  line {lineno}: {excerpt}")
    if total_controls:
        print(
            "\nA control character in a board is an escape interpreted in a "
            "non-raw string (\\a, \\t, \\r from a Windows path). Restore "
            "the original text.\n",
            file=sys.stderr,
        )
        status = 1

    violations = schema_violations(
        _items_in(expand_board_lines(path)), located=not indexed
    )
    if violations:
        print(f"{args.file}: {len(violations)} board schema violation(s)\n")
        for violation in violations:
            print(f"  {violation}")
        print()
        status = 1

    # Reports read the given board's own repository, never the stack root's
    # (the two are one for the default `backlog.md`).
    aged = aged_items(path.parent) if path.name == "backlog.md" else []
    if aged:
        # Report at orientation; re-validate or delete in the next filing sweep.
        print(
            f"[report] {len(aged)} item(s) with no basis untouched past "
            f"{AGING_DAYS} days - re-validate against the current tree or delete\n"
        )
        for item_id, days in aged[:20]:
            print(f"  {item_id}  {days} days")
        print()

    cited = reference_artifacts(path.parent) if path.name == "backlog.md" else [path]
    hashes = unresolved_hashes(cited, object_stores(ROOT))
    if hashes:
        # Report here; the conformance scan ratchets the count per member.
        sites = sum(len(v) for v in hashes.values())
        print(
            f"[report] {sites} citation(s) of {len(hashes)} commit hash(es) no "
            "stack repository's default branch or tag reaches - cite the PR "
            "until it lands, then the landed commit\n"
        )
        for token, uses in sorted(hashes.items()):
            where = ", ".join(f"{name}:{line}" for name, line in uses[:3])
            print(f"  {token}  {where}")
        print()

    if refs:
        # Report-only until ATLAS-LINT-CALIB normalizes the corpus
        # (closure markers vary by board era; separator mojibake). The
        # duplicate-id gate below stays hard.
        print(
            f"[report] {len(refs)} unreconciled ATLAS-* mention(s) in "
            "live-item prose - see ATLAS-LINT-CALIB\n"
        )

    if not dupes:
        print(f"{args.file}: all item ids unique")
        return status

    print(f"{args.file}: {len(dupes)} duplicated item id(s)\n")
    for item_id, uses in sorted(dupes.items()):
        print(f"  {item_id}")
        for use_path, lineno, title in uses:
            print(f"    {use_path.name}:{lineno}: {title}")
        prefix = item_id.rsplit("-", 1)[0]
        if item_id.rsplit("-", 1)[1].isdigit():
            print(f"    -> a free id for this family is {next_free_across(id_files, prefix)}")
        print()
    print(
        "Each id is an anchor cited by ADRs, commits and claims. Renumber the "
        "later item and move its inbound references with it.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
