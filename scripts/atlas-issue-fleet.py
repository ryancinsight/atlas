#!/usr/bin/env python3
"""Relation-aware issue resolution for the Atlas fleet.

One open-issue graph across the meta-repository and every recorded member,
because a fix routinely spans them: an Atlas verification harness consumes a
member provider, a provider issue blocks two consumers, and one PR can resolve
several related issues. The tool makes the two rules in that sentence
checkable instead of remembered:

- a resolution is a pull request whose *closing references* name every issue
  it resolves (``Closes owner/repo#N``, one line per issue, all of them);
- sub-issues, cross-repository references and PR references form one graph, so
  a parent is not reported complete while a child is open.

Commands:

    python scripts/atlas-issue-fleet.py inventory --json .tmp/issue-fleet.json
    python scripts/atlas-issue-fleet.py report
    python scripts/atlas-issue-fleet.py cohorts
    python scripts/atlas-issue-fleet.py closing atlas#952 moirai#785
    python scripts/atlas-issue-fleet.py check-pr moirai 812 --expect moirai#785 moirai#786
    python scripts/atlas-issue-fleet.py file --repo atlas --title ... --body-file ...

``inventory`` is the only command that talks to GitHub for reads; ``report``,
``cohorts`` and ``closing`` are offline over its JSON. ``check-pr`` fails
unless every ``--expect`` issue is linked (and closed after merge). Exit 2 is
an invocation or fetch failure; exit 1 is a linkage failure.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

from atlas_issue_fleet import (
    BODY_REFERENCE,
    CLOSING,
    Fleet,
    InvocationError,
    Issue,
    OWNER,
    PullRequest,
    Ref,
    fetch_fleet,
    ref_key,
)


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def body_references(issue: Issue) -> set[Ref]:
    """Intra- and inter-repository issue references written in the body."""
    found: set[Ref] = set()
    for owner, repo, number in BODY_REFERENCE.findall(issue.body):
        if owner.lower() == OWNER and not (repo.lower() == issue.repo.lower() and int(number) == issue.number):
            found.add(Ref(repo, int(number)))
    return found


def merged_reference_gaps(fleet: Fleet) -> list[Issue]:
    """Open issues a merged PR already claims to close.

    These are not closed automatically because the repository reopens an item
    when the merged acceptance replay still finds a defect. They are the
    highest-priority review queue: either finish the residual or close with
    evidence.
    """
    return [issue for issue in fleet.issues if any(state == "MERGED" for _, state, _ in issue.pull_requests)]


def orphan_children(fleet: Fleet) -> list[Issue]:
    """Open children whose parent is not in the open set."""
    open_keys = {ref_key(issue.repo, issue.number) for issue in fleet.issues}
    return [issue for issue in fleet.issues if issue.parent and ref_key(issue.parent.repo, issue.parent.number) not in open_keys]


def completed_parents(fleet: Fleet) -> list[Issue]:
    """Open parents whose every sub-issue is closed and has no open PR."""
    return [
        issue
        for issue in fleet.issues
        if issue.children and all(state == "CLOSED" for _, state in issue.children)
    ]


def unlinked_prs(fleet: Fleet) -> list[PullRequest]:
    """Open PRs that resolve no issue, or whose body references one without
    a closing keyword (a link GitHub will not act on)."""
    unlinked: list[PullRequest] = []
    for pr in fleet.pull_requests:
        if pr.closing:
            continue
        mentions = {
            Ref(repo, int(number))
            for _, repo, number in BODY_REFERENCE.findall(pr.body)
            if _.lower() == OWNER
        }
        if mentions and not CLOSING.search(pr.body):
            unlinked.append(pr)
        elif not mentions:
            unlinked.append(pr)
    return unlinked


def duplicate_title_groups(fleet: Fleet) -> list[list[Issue]]:
    groups: dict[tuple[str, str], list[Issue]] = {}
    for issue in fleet.issues:
        groups.setdefault((issue.repo.lower(), normalize_title(issue.title)), []).append(issue)
    return [group for group in groups.values() if len(group) > 1]


def cohorts(fleet: Fleet) -> list[list[Ref]]:
    """Related issue sets a single PR may resolve, each fully linked.

    A cohort is a sub-issue tree (parent plus open children) and, secondarily,
    issues joined by explicit cross-repository body references. Sorted by size
    so the largest linkable unit is visible first.
    """
    parent = {ref_key(issue.repo, issue.number): issue for issue in fleet.issues}
    seen: set[tuple[str, int]] = set()
    groups: list[set[Ref]] = []
    for issue in fleet.issues:
        key = ref_key(issue.repo, issue.number)
        if key in seen:
            continue
        group = {issue.ref}
        queue = [issue]
        while queue:
            current = queue.pop()
            neighbours = [child for child, _ in current.children]
            neighbours.extend(body_references(current))
            for ref in neighbours:
                if ref_key(ref.repo, ref.number) not in parent:
                    continue
                in_key = ref_key(ref.repo, ref.number)
                if in_key in seen:
                    continue
                seen.add(in_key)
                group.add(ref)
                queue.append(parent[in_key])
        seen.add(key)
        if len(group) > 1:
            groups.append(group)
    return [sorted(group) for group in sorted(groups, key=len, reverse=True)]


def closing_block(refs: Iterable[Ref]) -> str:
    """The PR-body block that links every issue in a cohort, once each.

    Repository names are case-insensitive on GitHub, so a cohort assembled from
    a title and a body reference must not emit ``Moirai#785`` and
    ``moirai#785`` as two closes. The first spelling wins; ordering is
    case-insensitive so the block is stable across callers.
    """
    unique: dict[tuple[str, int], Ref] = {}
    for ref in refs:
        unique.setdefault(ref_key(ref.repo, ref.number), ref)
    ordered = sorted(unique.values(), key=lambda ref: (ref.repo.lower(), ref.number))
    return "\n".join(f"Closes {ref.slug}" for ref in ordered)


def check_linkage(pr: PullRequest, expected: Iterable[Ref], merged_issue_states: dict[tuple[str, int], str]) -> list[str]:
    """Empty when every expected issue is linked (and closed after merge)."""
    linked = {ref_key(ref.repo, ref.number) for ref, _ in pr.closing}
    failures: list[str] = []
    for ref in sorted(set(expected)):
        key = ref_key(ref.repo, ref.number)
        if key not in linked:
            failures.append(f"{pr.repo}#{pr.number} does not link {ref.slug}")
            continue
        if pr.state == "MERGED" and merged_issue_states.get(key) != "CLOSED":
            failures.append(f"{pr.repo}#{pr.number} merged but {ref.slug} is {merged_issue_states.get(key, 'missing')}")
    return failures


def _load(path: Path) -> Fleet:
    try:
        return Fleet.from_json(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError) as error:
        raise InvocationError(f"cannot read fleet graph {path}: {error}") from error


def report(fleet: Fleet) -> int:
    from collections import Counter

    per_repo = Counter(issue.repo for issue in fleet.issues)
    print(f"Fleet: {len(fleet.issues)} open issues, {len(fleet.pull_requests)} open PRs, {len(fleet.repos)} repositories")
    print("Issues by repository: " + ", ".join(f"{repo} {count}" for repo, count in per_repo.most_common()))

    parents = [issue for issue in fleet.issues if issue.children]
    children = [issue for issue in fleet.issues if issue.parent]
    cross = [(issue, child) for issue in parents for child, _ in issue.children if child.repo.lower() != issue.repo.lower()]
    print(f"Sub-issues: {len(parents)} parents, {len(children)} children, {sum(len(i.children) for i in parents)} edges, {len(cross)} cross-repository")

    merged = merged_reference_gaps(fleet)
    print(f"Resolved by a merged PR but still open (acceptance review): {len(merged)}")
    for issue in merged:
        refs = ", ".join(pr.slug for pr, state, _ in issue.pull_requests if state == "MERGED")
        print(f"  {issue.ref.slug} <- {refs}: {issue.title[:100]}")

    linked = [issue for issue in fleet.issues if issue.pull_requests]
    print(f"Issues linked to an open PR: {len(linked)}")
    completed = completed_parents(fleet)
    if completed:
        print(f"Parents with every child closed: {len(completed)}")
        for issue in completed:
            print(f"  {issue.ref.slug}: {issue.title[:100]}")
    orphans = orphan_children(fleet)
    if orphans:
        print(f"Children whose parent is closed/absent: {len(orphans)}")
        for issue in orphans:
            assert issue.parent is not None
            print(f"  {issue.ref.slug} -> {issue.parent.slug}: {issue.title[:100]}")

    unlinked = unlinked_prs(fleet)
    print(f"Open PRs without a closing reference: {len(unlinked)}")
    for pr in unlinked[:20]:
        print(f"  {pr.repo}#{pr.number} {'[draft] ' if pr.draft else ''}{pr.title[:90]}")
    if len(unlinked) > 20:
        print(f"  ... {len(unlinked) - 20} more")

    duplicates = duplicate_title_groups(fleet)
    print(f"Duplicate-title groups in one repository: {len(duplicates)}")
    for group in duplicates:
        print("  " + ", ".join(issue.ref.slug for issue in group) + f": {group[0].title[:90]}")
    return 0


def render_cohorts(fleet: Fleet) -> int:
    groups = cohorts(fleet)
    print(f"Cohorts: {len(groups)} linkable multi-issue sets")
    for group in groups:
        print("  " + ", ".join(ref.slug for ref in group))
    return 0


def check_pr(repo: str, number: int, expected: list[Ref]) -> int:
    completed = subprocess.run(
        ["gh", "pr", "view", str(number), "-R", f"{OWNER}/{repo}", "--json",
         "number,title,url,state,body,isDraft,headRefName,closingIssuesReferences"],
        capture_output=True, encoding="utf-8", errors="replace", check=False,
    )
    if completed.returncode != 0:
        raise InvocationError(f"gh pr view: {completed.stderr.strip()[-400:]}")
    node = json.loads(completed.stdout)
    pr = PullRequest.from_api(repo, node, node["state"])
    if pr.state == "MERGED":
        # `gh pr view` does not carry the closing issues' state, and a merged
        # PR must have actually closed every issue it links.
        states = _issue_states(set(expected) | {ref for ref, _ in pr.closing})
    else:
        states = {}
    failures = check_linkage(pr, expected, states)
    if failures:
        for failure in failures:
            print(f"FAIL {failure}")
        return 1
    print(f"OK {pr.repo}#{pr.number} links {len(set(expected))} issue(s): " + ", ".join(ref.slug for ref in sorted(set(expected))))
    extras = sorted(set(ref for ref, _ in pr.closing) - set(expected))
    if extras:
        print("Also closes: " + ", ".join(ref.slug for ref in extras))
    return 0


def file_issue(args: argparse.Namespace) -> int:
    body = args.body if args.body is not None else Path(args.body_file).read_text(encoding="utf-8")
    issues = json.loads(subprocess.run(
        ["gh", "issue", "list", "-R", f"{OWNER}/{args.repo}", "--state", "open", "--limit", "500", "--json", "number,title,url"],
        capture_output=True, encoding="utf-8", errors="replace", check=True,
    ).stdout)
    wanted = normalize_title(args.title)
    duplicate = next((issue for issue in issues if normalize_title(issue["title"]) == wanted), None)
    if duplicate and not args.allow_duplicate:
        print(f"EXISTS {OWNER}/{args.repo}#{duplicate['number']} {duplicate['url']}")
        return 0
    create = ["gh", "issue", "create", "-R", f"{OWNER}/{args.repo}", "--title", args.title, "--body", body]
    for label in args.label:
        create.extend(["--label", label])
    if args.dry_run:
        print("DRY-RUN " + " ".join(create))
        return 0
    url = subprocess.run(create, capture_output=True, encoding="utf-8", errors="replace", check=True).stdout.strip()
    print(f"CREATED {url}")
    if args.parent:
        parent = Ref.parse(args.parent)
        mutation = """
        mutation($parent: ID!, $child: ID!) {
          addSubIssue(input: {issueId: $parent, subIssueId: $child}) {
            issue { number }
          }
        }
        """
        ids = subprocess.run(
            ["gh", "api", "graphql", "--input", "-"],
            input=json.dumps({
                "query": mutation,
                "variables": {
                    "parent": _issue_id(parent),
                    "child": _issue_id(Ref(args.repo, int(url.rsplit("/", 1)[-1]))),
                },
            }),
            capture_output=True, encoding="utf-8", errors="replace", check=False,
        )
        if ids.returncode != 0:
            print(f"FAILED to attach {url} under {parent.slug}: {ids.stderr.strip()[-300:]}", file=sys.stderr)
            return 1
        print(f"SUB-ISSUE of {parent.slug}")
    return 0


def _issue_states(refs: Iterable[Ref]) -> dict[tuple[str, int], str]:
    states: dict[tuple[str, int], str] = {}
    for ref in refs:
        completed = subprocess.run(
            ["gh", "issue", "view", str(ref.number), "-R", f"{OWNER}/{ref.repo}", "--json", "state"],
            capture_output=True, encoding="utf-8", errors="replace", check=False,
        )
        if completed.returncode != 0:
            raise InvocationError(f"gh issue view {ref.slug}: {completed.stderr.strip()[-300:]}")
        states[ref_key(ref.repo, ref.number)] = json.loads(completed.stdout)["state"]
    return states


def _issue_id(ref: Ref) -> str:
    completed = subprocess.run(
        ["gh", "api", "graphql", "-f",
         f'query={{repository(owner:"{OWNER}",name:"{ref.repo}"){{issue(number:{ref.number}){{id}}}}}}',
         "--jq", ".data.repository.issue.id"],
        capture_output=True, encoding="utf-8", errors="replace", check=True,
    )
    return completed.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    # Titles and bodies carry mathematical symbols; a Windows console defaults
    # to cp1252 and would otherwise turn a report into a traceback.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--json", default=".tmp/issue-fleet.json", help="inventory cache path")
    commands = parser.add_subparsers(dest="command", required=True)

    inventory = commands.add_parser("inventory", help="fetch the fleet graph")
    inventory.add_argument("--repo", action="append", default=None, help="restrict to a repository name")

    commands.add_parser("report", help="offline linkage report over the inventory")
    commands.add_parser("cohorts", help="offline multi-issue cohorts")

    closing = commands.add_parser("closing", help="print the closing block for a cohort")
    closing.add_argument("refs", nargs="+", metavar="REPO#N")

    check = commands.add_parser("check-pr", help="verify a PR links every expected issue")
    check.add_argument("repo")
    check.add_argument("number", type=int)
    check.add_argument("--expect", nargs="+", required=True, metavar="REPO#N")

    file_parser = commands.add_parser("file", help="file a bug, deduplicated and optionally as a sub-issue")
    file_parser.add_argument("--repo", required=True)
    file_parser.add_argument("--title", required=True)
    group = file_parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--body")
    group.add_argument("--body-file")
    file_parser.add_argument("--label", action="append", default=[])
    file_parser.add_argument("--parent", metavar="REPO#N")
    file_parser.add_argument("--allow-duplicate", action="store_true")
    file_parser.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "inventory":
            fleet = fetch_fleet(args.repo)
            path = Path(args.json)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(fleet.to_json(), indent=1), encoding="utf-8")
            print(f"Wrote {len(fleet.issues)} issues and {len(fleet.pull_requests)} PRs to {path}")
            return 0
        if args.command == "check-pr":
            return check_pr(args.repo, args.number, [Ref.parse(ref) for ref in args.expect])
        if args.command == "file":
            return file_issue(args)
        if args.command == "closing":
            print(closing_block(Ref.parse(ref) for ref in args.refs))
            return 0
        fleet = _load(Path(args.json))
        return report(fleet) if args.command == "report" else render_cohorts(fleet)
    except InvocationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
