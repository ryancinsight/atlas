#!/usr/bin/env python3
"""Fail when a recorded gitlink has drifted from its member's default branch.

Atlas records one commit per member. That pin is what every gate measures: the
conformance ratchet, the artifact budgets and the board audits all read the
member tree the pin selects, not whatever the member has since merged. A pin
left behind therefore does not merely age -- it silently redirects verification
onto superseded state. On 2026-09-21 all twenty-five members were behind their
defaults, by 2 to 701 commits, and the ratchet was measuring member boards at
commits predating their compaction; three unrelated pull requests failed on
debt those members had already deleted.

Two conditions, deliberately separated:

    behind      the pin is an ancestor of the default tip and `--max-behind`
                commits or fewer separate them -- ordinary sweep lag, clean;
                more than that is drift, and fails unless a waiver explains it
    ahead       the default tip is not a descendant of the pin: atlas records a
                commit that is not on the member's default branch at all. This
                is the worse condition and a different one -- not late, wrong.
                It fails on its own, and no waiver excuses it, because a waiver
                records a pin deliberately held *back*, which this is not.

Default resolution uses the network: `git ls-remote --symref <url> HEAD` reads
the member's published default branch and its tip. The alternative -- a local
clone's `origin/HEAD` -- is itself cached state that goes stale exactly when
this check matters most, so trusting it would let the guard agree with a drift
it exists to find. The scan fetches only if the advertised commit is missing
locally and measures that exact commit even if the branch moves during fetch.
CI runs the network check on a schedule and on gitlink changes.

An unreachable remote, or a pin whose object the member clone does not carry,
is reported as `unavailable` and exits 2. That is neither a pass nor drift: the
measurement did not happen. Only a member actually measured can be called
clean, so an offline run can never turn a drifted pin green.

Exit status:

    0   every member measured, none drifted, no off-default pin
    1   unexplained drift, an off-default pin, or a malformed waiver
    2   at least one member could not be measured (and nothing failed under 1)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_git_process import (  # noqa: E402
    GitProcessError,
    execute as execute_git,
)
from atlas_stack import ROOT  # noqa: E402

WAIVERS = Path(__file__).resolve().parent / "pin-drift-waivers.json"
WAIVER_FIELDS = ("member", "reason", "reopen")
BOUNDED_WAIVER_FIELDS = ("gitlink", "tip_tree", "max_commits")
GITLINK_MODE = "160000"
SYMREF = re.compile(r"^ref:\s+refs/heads/(\S+)\s+HEAD$", re.MULTILINE)
OBJECT_ID = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")

# Private scratch namespace for the branch this tool fetches to measure
# distance. Never `refs/remotes/*`: a bare `git fetch <url> <branch>` (no
# colon) still opportunistically updates the matching remote-tracking ref
# when `<url>` equals a configured remote's URL, and a destination under
# `refs/remotes/` risks colliding with the *caller's* own tracking ref when
# `-C`/git-dir resolution lands on the wrong repository. That is exactly
# ATLAS-ORIGIN-REF-CLOBBER-2026-09-21: a sweep fetching five different
# members' `main` landed each, forced, in Atlas's own `refs/remotes/origin/
# main` in turn. `refs/scratch/` is disposable, reused across members, and
# never read by anything but this measurement.
SCRATCH_REF_PREFIX = "refs/scratch/"
SCRATCH_HEAD_REF = f"{SCRATCH_REF_PREFIX}atlas-pin-drift-head"


def fetch_refspec(branch: str, destination: str = SCRATCH_HEAD_REF) -> str:
    """Build a branch fetch refspec confined to the caller's scratch ref."""
    source = branch if branch.startswith("refs/heads/") else f"refs/heads/{branch}"
    if not destination.startswith(SCRATCH_REF_PREFIX):
        raise ValueError("Atlas fetch destination must be a scratch ref")
    return f"+{source}:{destination}"


# Every refspec this tool ever passes to `git fetch`, in the form a caller
# might supply a branch name. Exercised by
# `test_atlas_pin_drift.FetchRefspecTestCase` so a future edit that routes a
# fetch destination back through `refs/remotes/` fails the suite immediately
# rather than waiting for another clobbered tracking ref to surface it.
FETCH_REFSPECS = tuple(fetch_refspec(branch) for branch in ("main", "master", "trunk"))

# One commit of lag is the race between a member landing a pull request and the
# next integration sweep advancing the pin; failing on it would make the gate
# red as a matter of course, and a gate nobody can keep green is worse than no
# gate. Two is already outside that race: the shallowest drift in the sweep
# that motivated this check was 2 commits, so this threshold catches every
# member of the observed defect population without firing on the unavoidable
# merge-then-sweep window.
DEFAULT_MAX_BEHIND = 1
DEFAULT_TIMEOUT_SECONDS = 120
DEFAULT_JOBS = 8


@dataclass(frozen=True, slots=True)
class Reading:
    """What one member's pin measured against its published default branch."""

    member: str
    url: str | None
    gitlink: str | None
    branch: str | None = None
    tip: str | None = None
    behind: int | None = None
    ahead: int | None = None
    tip_tree: str | None = None
    unavailable: str | None = None


def _text(result) -> str:
    return result.stdout.decode("utf-8", errors="replace")


def _git(repo: Path, *args: str, timeout: int):
    return execute_git(repo, ("--no-replace-objects", *args), timeout=timeout)


def member_urls(repo: Path, rev: str, timeout: int) -> dict[str, str | None]:
    """Registered member name -> remote URL, read from `.gitmodules` at `rev`.

    Applies `atlas_stack`'s universe rule -- a `repos/<name>` path registered in
    `.gitmodules`, never a directory listing -- to the revision under test
    rather than to the checked-out file, so the pins judged and the members
    judged come from the same commit.
    """
    result = _git(
        repo,
        "config",
        "--null",
        "--blob",
        f"{rev}:.gitmodules",
        "--get-regexp",
        r"^submodule\..*\.(path|url)$",
        timeout=timeout,
    )
    if result.returncode != 0:
        raise GitProcessError(
            f"cannot read .gitmodules at {rev}: "
            f"{result.stderr.decode('utf-8', errors='replace').strip()}"
        )
    paths: dict[str, str] = {}
    urls: dict[str, str] = {}
    for record in result.stdout.decode("utf-8").split("\0"):
        key, _, value = record.partition("\n")
        section, _, field = key.rpartition(".")
        if field == "path":
            paths[section] = value
        elif field == "url":
            urls[section] = value.strip()
    resolved = {}
    for section, path in paths.items():
        prefix, _, name = path.rpartition("/")
        if prefix == "repos" and name and name not in {".", ".."}:
            if name in resolved:
                raise GitProcessError(f"duplicate registration for repos/{name}")
            resolved[name] = urls.get(section) or None
    return resolved


def recorded_gitlinks(repo: Path, rev: str, timeout: int) -> dict[str, str]:
    """Registered member name -> the commit atlas records for it at `rev`."""
    result = _git(repo, "ls-tree", "-z", rev, "repos/", timeout=timeout)
    if result.returncode != 0:
        raise GitProcessError(
            f"cannot list repos/ at {rev}: "
            f"{result.stderr.decode('utf-8', errors='replace').strip()}"
        )
    gitlinks: dict[str, str] = {}
    for record in _text(result).split("\0"):
        if not record.strip():
            continue
        meta, _, path = record.partition("\t")
        fields = meta.split()
        if len(fields) >= 3 and fields[0] == GITLINK_MODE:
            gitlinks[path.strip().rsplit("/", 1)[-1]] = fields[2]
    return gitlinks


def published_default(repo: Path, url: str, timeout: int) -> tuple[str, str]:
    """The member's default branch name and tip, read from the remote.

    Raises `GitProcessError` when the remote cannot be reached, so the caller
    records the member as unmeasured instead of clean.
    """
    result = _git(repo, "ls-remote", "--symref", "--", url, "HEAD", timeout=timeout)
    if result.returncode != 0:
        raise GitProcessError(
            f"ls-remote failed: "
            f"{result.stderr.decode('utf-8', errors='replace').strip() or 'no output'}"
        )
    out = _text(result)
    match = SYMREF.search(out)
    if match is None:
        raise GitProcessError("remote published no symbolic HEAD")
    branch = match.group(1)
    for line in out.splitlines():
        # The symref line answers with the same `HEAD` in its second field, so
        # it must be skipped explicitly or it is read as the tip itself.
        if line.startswith("ref:"):
            continue
        sha, _, ref = line.partition("\t")
        if ref.strip() == "HEAD" and OBJECT_ID.fullmatch(sha.strip()):
            return branch, sha.strip()
    raise GitProcessError("remote published no HEAD tip")


def tip_identity(clone: Path, tip: str, timeout: int) -> tuple[bool, str] | None:
    result = _git(clone, "rev-parse", "--is-shallow-repository", "--verify", "--quiet",
                  f"{tip}^{{tree}}", timeout=timeout)
    if result.returncode == 1:
        return None
    fields = _text(result).splitlines()
    if (result.returncode != 0 or len(fields) != 2 or fields[0] not in {"true", "false"}
            or OBJECT_ID.fullmatch(fields[1]) is None):
        raise GitProcessError(f"unreadable git tree or shallow status for advertised tip {tip}")
    return fields[0] == "true", fields[1]


def fetch_default_branch(
    repo: Path, url: str, branch: str, timeout: int, *, destination: str = SCRATCH_HEAD_REF,
) -> None:
    """Load branch objects into the caller's scratch ref for an exact-tip check."""
    fetched = _git(
        repo, "fetch", "--no-tags", "--no-write-fetch-head", "--refmap=", "--quiet",
        "--", url, fetch_refspec(branch, destination), timeout=timeout,
    )
    if fetched.returncode != 0:
        detail = fetched.stderr.decode("utf-8", errors="replace").strip() or "no output"
        raise GitProcessError(f"fetch failed for {repo} branch {branch}: {detail}")


def distance(
    clone: Path, url: str, branch: str, gitlink: str, tip: str, timeout: int
) -> tuple[int, int, str]:
    """Measure against the advertised commit and fetch only when its tree is absent."""
    identity = tip_identity(clone, tip, timeout)
    if identity is None:
        fetch_default_branch(clone, url, branch, timeout)
        identity = tip_identity(clone, tip, timeout)
        if identity is None:
            raise GitProcessError(f"advertised default {branch} at {tip} is unavailable after fetch")
    shallow, tip_tree = identity
    if gitlink == tip:
        return 0, 0, tip_tree
    if shallow:
        raise GitProcessError("cannot count an exact default-branch distance with shallow history")
    counted = _git(
        clone,
        "rev-list",
        "--left-right",
        "--count",
        f"{gitlink}...{tip}",
        timeout=timeout,
    )
    if counted.returncode != 0:
        raise GitProcessError(
            "cannot count against the default tip (is the recorded commit present?): "
            f"{counted.stderr.decode('utf-8', errors='replace').strip() or 'no output'}"
        )
    fields = _text(counted).split()
    if len(fields) != 2 or not all(field.isdigit() for field in fields):
        raise GitProcessError(f"unreadable rev-list output: {_text(counted)!r}")
    ahead, behind = (int(field) for field in fields)
    return behind, ahead, tip_tree


def measure(repo: Path, member: str, url: str | None, gitlink: str | None, timeout: int) -> Reading:
    if gitlink is None or url is None:
        missing = "committed gitlink" if gitlink is None else "registered URL"
        return Reading(member, url, gitlink, unavailable=f"no {missing} for repos/{member}")
    try:
        branch, tip = published_default(repo, url, timeout)
    except GitProcessError as exc:
        return Reading(member, url, gitlink, unavailable=f"default branch unresolved: {exc}")
    clone = repo / "repos" / member
    if not (clone / ".git").exists():
        return Reading(
            member, url, gitlink, branch, tip,
            unavailable=f"no member clone at repos/{member}",
        )
    try:
        behind, ahead, tip_tree = distance(clone, url, branch, gitlink, tip, timeout)
    except GitProcessError as exc:
        return Reading(member, url, gitlink, branch, tip, unavailable=str(exc))
    return Reading(member, url, gitlink, branch, tip, behind, ahead, tip_tree)


def load_waivers(path: Path) -> tuple[dict[str, dict], list[str]]:
    """Member -> waiver, plus every reason a declared waiver is unusable."""
    if not path.is_file():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return {}, [f"{path}: unreadable ({exc})"]
    if not isinstance(data, dict) or not isinstance(data.get("waivers"), list):
        return {}, [f"{path}: root must contain a `waivers` list"]
    waivers: dict[str, dict] = {}
    problems: list[str] = []
    for entry in data["waivers"]:
        values = [entry.get(field) if isinstance(entry, dict) else None for field in WAIVER_FIELDS]
        if not all(isinstance(value, str) and value.strip() for value in values):
            problems.append(
                f"{path}: waiver needs non-empty string "
                f"`{'`, `'.join(WAIVER_FIELDS)}`: {entry!r}"
            )
            continue
        bounded = any(field in entry for field in BOUNDED_WAIVER_FIELDS)
        if bounded:
            gitlink = entry.get("gitlink")
            tip_tree = entry.get("tip_tree")
            max_commits = entry.get("max_commits")
            if (
                not isinstance(gitlink, str)
                or OBJECT_ID.fullmatch(gitlink) is None
                or not isinstance(tip_tree, str)
                or OBJECT_ID.fullmatch(tip_tree) is None
                or not isinstance(max_commits, int)
                or isinstance(max_commits, bool)
                or max_commits < 0
            ):
                problems.append(
                    f"{path}: bounded waiver needs lowercase Git IDs for `gitlink` and `tip_tree` and "
                    "non-negative integer `max_commits`: "
                    f"{entry!r}"
                )
                continue
        member = entry["member"]
        if member in waivers:
            problems.append(f"{path}: duplicate waiver for {member}")
        else:
            waivers[member] = entry
    return waivers, problems


def report(
    readings: list[Reading], waivers: dict[str, dict], max_behind: int,
    emit: Callable[[str], None] = print,
) -> tuple[int, int, int]:
    """Print one verdict per member; return (failures, waived, unavailable)."""
    failures = waived = unavailable = 0
    for reading in sorted(readings, key=lambda item: item.member):
        if reading.unavailable is not None:
            unavailable += 1
            emit(f"UNAVAILABLE: {reading.member} -- {reading.unavailable}")
            emit("        Not measured, so not clean. Resolve the reported input and retry.")
            continue
        where = f"{reading.branch} @ {reading.tip[:10]}"
        if reading.ahead:
            failures += 1
            emit(f"OFF-DEFAULT: {reading.member} -- pin {reading.gitlink[:10]} is not on {where}")
            emit(
                f"        {reading.ahead} commit(s) of the pin are absent from the default "
                f"branch, which trails it by {reading.behind}."
            )
            emit(
                "        Atlas records a commit the member does not publish. Land it on the "
                "default branch or re-pin; a waiver does not cover this."
            )
            continue
        if reading.behind <= max_behind:
            emit(f"ok: {reading.member} -- {reading.behind} behind {where}")
            continue
        entry = waivers.get(reading.member)
        if entry is None:
            failures += 1
            emit(
                f"PIN DRIFT: {reading.member} -- {reading.behind} commit(s) behind {where} "
                f"(pin {reading.gitlink[:10]}, allowed {max_behind})"
            )
            emit(
                f"        Advance the gitlink: git -C repos/{reading.member} fetch origin "
                f"{reading.branch} && git add repos/{reading.member}"
            )
            emit("        Holding it deliberately? Record the reason and re-open trigger.")
            continue
        expected_gitlink = entry.get("gitlink")
        bounded_max = entry.get("max_commits")
        if expected_gitlink is not None and reading.gitlink != expected_gitlink:
            failures += 1
            emit(
                f"WAIVER MISMATCH: {reading.member} -- pin {reading.gitlink[:10]} "
                f"does not match the bounded waiver gitlink {expected_gitlink[:10]}"
            )
            continue
        expected_tree = entry.get("tip_tree")
        if expected_tree is not None and reading.tip_tree != expected_tree:
            failures += 1
            emit(
                f"WAIVER MISMATCH: {reading.member} -- default tip tree "
                f"{reading.tip_tree[:10]} does not match bounded waiver tree "
                f"{expected_tree[:10]}"
            )
            continue
        if bounded_max is not None and reading.behind > bounded_max:
            failures += 1
            emit(
                f"WAIVER EXPIRED: {reading.member} -- {reading.behind} commit(s) "
                f"behind exceeds bounded waiver limit {bounded_max}"
            )
            continue
        waived += 1
        emit(
            f"waived: {reading.member} -- {reading.behind} behind {where} "
            f"(pin {reading.gitlink[:10]})"
        )
        emit(f"        {entry['reason']}")
        emit(f"        re-open: {entry['reopen']}")
    return failures, waived, unavailable


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=str(ROOT), help="meta-repository to read pins from")
    parser.add_argument("--rev", default="HEAD", help="revision whose recorded pins are judged")
    parser.add_argument("--waivers", default=str(WAIVERS))
    parser.add_argument(
        "--max-behind",
        type=int,
        default=DEFAULT_MAX_BEHIND,
        help=f"commits of sweep lag tolerated before drift is reported (default {DEFAULT_MAX_BEHIND})",
    )
    parser.add_argument(
        "--member", action="append", default=None, help="restrict the scan to this member (repeatable)"
    )
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--json", action="store_true", help="emit the exact measured revisions and verdict")
    parser.add_argument(
        "--jobs",
        type=int,
        default=DEFAULT_JOBS,
        help=f"members measured concurrently (default {DEFAULT_JOBS})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    diagnostics: list[str] = []
    emit = diagnostics.append if args.json else print
    readings: list[Reading] = []
    atlas_revision = None
    failures = waived = unavailable = 0
    problems: list[str] = []
    try:
        repo = Path(args.repo).resolve()
        if args.jobs < 1 or args.timeout < 1 or args.max_behind < 0:
            raise ValueError("--jobs and --timeout must be positive and --max-behind non-negative")
        resolved = _git(repo, "rev-parse", "--verify", "--end-of-options",
                        f"{args.rev}^{{commit}}", timeout=args.timeout)
        if resolved.returncode != 0:
            raise GitProcessError(f"cannot resolve Atlas revision {args.rev}")
        atlas_revision = _text(resolved).strip()
        urls = member_urls(repo, atlas_revision, args.timeout)
        gitlinks = recorded_gitlinks(repo, atlas_revision, args.timeout)
        if not urls:
            raise GitProcessError(f"no registered Atlas members at {atlas_revision}")
        selected = set(args.member or urls)
        if unknown := selected - urls.keys():
            raise ValueError(f"unknown registered members: {', '.join(sorted(unknown))}")
        waivers, problems = load_waivers(Path(args.waivers))
        for problem in problems:
            emit(f"WAIVER PROBLEM: {problem}")

        def read_member(name: str) -> Reading:
            return measure(repo, name, urls[name], gitlinks.get(name), args.timeout)

        with ThreadPoolExecutor(max_workers=min(args.jobs, len(selected))) as executor:
            readings = list(executor.map(read_member, sorted(selected)))
        failures, waived, unavailable = report(readings, waivers, args.max_behind, emit)
        for member in sorted(waivers.keys() - selected):
            emit(f"note: waiver for {member} explains nothing in this scan")
        suffix = f", {waived} waived" if waived else ""
        if problems or failures:
            emit(
                f"\natlas-pin-drift: FAIL - {failures} member(s) drifted or off-default"
                f"{suffix}, {len(problems)} malformed waiver(s)"
            )
            status = 1
        elif unavailable:
            emit(
                f"\natlas-pin-drift: UNAVAILABLE - {unavailable} of {len(readings)} member(s) "
                f"could not be measured{suffix}; this is not a pass"
            )
            status = 2
        else:
            emit(f"atlas-pin-drift: OK - {len(readings) - waived} member(s) within {args.max_behind}{suffix}")
            status = 0
    except (GitProcessError, OSError, UnicodeError, ValueError) as exc:
        emit(f"atlas-pin-drift: ERROR - {exc}")
        status = 2
    if args.json:
        print(json.dumps({
            "atlas_revision": atlas_revision,
            "status": status,
            "max_behind": args.max_behind,
            "failures": failures,
            "waived": waived,
            "unavailable": unavailable,
            "malformed_waivers": len(problems),
            "readings": [asdict(reading) for reading in readings],
            "diagnostics": diagnostics,
        }, indent=2))
    return status


if __name__ == "__main__":
    sys.exit(main())
