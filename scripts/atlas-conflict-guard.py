#!/usr/bin/env python3
"""Audit fleet PR conflicts/triage, worktree conflicts, and Cargo.lock recovery."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_stack import ROOT, git, registered_members, worktree_entries  # noqa: E402

GIT_OP_MARKERS = ("MERGE_HEAD", "REBASE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD")
BATCH_SIZE = 10
ANCHOR_RE = re.compile(r"(?:#\d+|ATLAS-[A-Z0-9-]+|ADR[- ]\d+)", re.I)
CONFLICT_START = re.compile(r"^<<<<<<<(?:\s|$)")
CONFLICT_MID = re.compile(r"^=======\s*$")
CONFLICT_END = re.compile(r"^>>>>>>>(?:\s|$)")


def _slug_of(repo: Path) -> str | None:
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", (git(repo, "remote", "get-url", "origin") or "").strip())
    return m.group(1) if m else None


def _age_days(iso_ts: str, now: dt.datetime | None = None) -> float:
    if not iso_ts:
        return 0.0
    return ((now or dt.datetime.now(dt.timezone.utc)) - dt.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))).total_seconds() / 86400.0


def build_graphql_query(slugs: list[str]) -> str:
    parts = [
        f'r{i}: repository(owner: "{s.split("/", 1)[0]}", name: "{s.split("/", 1)[1]}") {{ nameWithOwner '
        "pullRequests(states: OPEN, first: 30, orderBy: {field: UPDATED_AT, direction: DESC}) { "
        "nodes { number title url headRefName mergeable mergeStateStatus updatedAt isDraft "
        "autoMergeRequest { enabledAt } commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } } }"
        for i, s in enumerate(slugs)
    ]
    return "query { " + " ".join(parts) + " }"


def _rollup_state(pr: dict[str, object]) -> str:
    commits = ((pr.get("commits") or {}).get("nodes") or []) if isinstance(pr.get("commits"), dict) else []
    if commits and isinstance(commits[0], dict):
        return str((((commits[0].get("commit") or {}).get("statusCheckRollup") or {}).get("state") or ""))
    return ""


def classify_pr(pr: dict[str, object], *, stale_days: int = 14, now: dt.datetime | None = None) -> str:
    mergeable, state, rollup = str(pr.get("mergeable") or ""), str(pr.get("mergeStateStatus") or ""), _rollup_state(pr)
    if mergeable == "CONFLICTING" or state == "DIRTY":
        return "CONFLICTING"
    if pr.get("isDraft"):
        if state == "CLEAN" and rollup == "SUCCESS":
            return "READY_DRAFT"
        return "STALE_DRAFT_REVIEW" if _age_days(str(pr.get("updatedAt") or ""), now) >= stale_days else "CLEAN"
    if state == "CLEAN" and not pr.get("autoMergeRequest"):
        return "READY_TO_MERGE"
    if state == "BEHIND":
        return "BEHIND"
    if state in ("BLOCKED", "UNSTABLE") or rollup in ("FAILURE", "ERROR"):
        return "CI_BLOCKED"
    return "CLEAN"


def fetch_fleet_prs(slugs: list[str], *, stale_days: int = 14, now: dt.datetime | None = None, gh_run=subprocess.run) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for start in range(0, len(slugs), BATCH_SIZE):
        proc = gh_run(["gh", "api", "graphql", "-f", f"query={build_graphql_query(slugs[start : start + BATCH_SIZE])}"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"gh api graphql failed: {proc.stderr.strip()}")
        for repo_obj in (json.loads(proc.stdout).get("data") or {}).values():
            if not isinstance(repo_obj, dict):
                continue
            slug = repo_obj.get("nameWithOwner", "")
            for pr in ((repo_obj.get("pullRequests") or {}).get("nodes") or []):
                upd, title, head = str(pr.get("updatedAt") or ""), str(pr.get("title") or ""), str(pr.get("headRefName") or "")
                rows.append({
                    "repo": slug, "number": pr.get("number"), "title": title, "url": pr.get("url", ""),
                    "head": head, "has_anchor": bool(ANCHOR_RE.search(f"{title} {head}")),
                    "draft": bool(pr.get("isDraft", False)), "auto_merge": bool(pr.get("autoMergeRequest")),
                    "mergeable": pr.get("mergeable", "UNKNOWN"), "merge_state": pr.get("mergeStateStatus", "UNKNOWN"),
                    "updated_at": upd, "age_days": round(_age_days(upd, now), 1),
                    "category": classify_pr(pr, stale_days=stale_days, now=now),
                })
    return rows


def has_conflict_markers(text: str) -> bool:
    state = 0
    for line in text.splitlines():
        if state == 0 and CONFLICT_START.match(line):
            state = 1
        elif state == 1 and CONFLICT_MID.match(line):
            state = 2
        elif state == 2 and CONFLICT_END.match(line):
            return True
    return False


def scan_worktree_state(path: Path) -> dict[str, object]:
    try:
        raw_gd = (git(path, "rev-parse", "--git-dir") or "").strip()
    except RuntimeError as exc:
        return {"path": str(path), "active_ops": [], "unmerged": [], "marker_files": [], "has_conflict": False, "skipped": str(exc)}
    git_dir = Path(raw_gd) if raw_gd else path / ".git"
    if not git_dir.is_absolute():
        git_dir = path / git_dir
    active_ops = [name for name in GIT_OP_MARKERS if (git_dir / name).exists()]
    unmerged = [p for p in (git(path, "diff", "--name-only", "--diff-filter=U") or "").splitlines() if p]
    modified = [p for p in (git(path, "diff", "--name-only") or "").splitlines() if p]
    marker_files = [
        rel for rel in sorted(set(unmerged + modified))
        if (path / rel).is_file() and (path / rel).stat().st_size <= 2_000_000
        and has_conflict_markers((path / rel).read_text(encoding="utf-8", errors="replace"))
    ]
    return {"path": str(path), "active_ops": active_ops, "unmerged": sorted(set(unmerged)), "marker_files": marker_files, "has_conflict": bool(active_ops or unmerged or marker_files)}


def _collect_slugs(root: Path, repo_filter: str | None) -> list[str]:
    if repo_filter:
        return [repo_filter]
    return list(dict.fromkeys(s for s in [_slug_of(root)] + [_slug_of(m) for m in registered_members(root)] if s))


def cmd_fleet_prs(args: argparse.Namespace) -> int:
    slugs = _collect_slugs(args.stack_root, args.repo)
    rows = fetch_fleet_prs(slugs, stale_days=args.stale_days)
    keys = ("CONFLICTING", "READY_TO_MERGE", "READY_DRAFT", "STALE_DRAFT_REVIEW", "BEHIND", "CI_BLOCKED")
    cats = {k: [r for r in rows if r["category"] == k] for k in keys}
    if args.format == "json":
        print(json.dumps({"repos_checked": len(slugs), "total_open": len(rows), "prs": rows}, indent=2))
    else:
        print(f"# Fleet Open PRs ({len(slugs)} repos, {len(rows)} open: " + ", ".join(f"{k}={len(v)}" for k, v in cats.items()) + ")\n")
        flagged = [r for r in rows if r["category"] != "CLEAN"]
        if flagged:
            print("| Category | Repo | PR | Age | Anchor | Title |\n|---|---|---:|---:|---|---|")
            for r in sorted(flagged, key=lambda x: (str(x["category"]), -float(x["age_days"]))):
                print(f"| `{r['category']}` | `{r['repo']}` | [#{r['number']}]({r['url']}) | {r['age_days']}d | {'yes' if r['has_anchor'] else 'NO'} | {str(r['title']).replace('|', '/')[:50]} |")
    return 1 if args.fail_on_conflicts and cats["CONFLICTING"] else 0


def run_triage_prs(rows: list[dict[str, object]], *, enable_auto_merge: bool, apply: bool, gh_run=subprocess.run) -> tuple[int, int, int]:
    merged = flagged = failures = 0
    for r in rows:
        cat, url = str(r["category"]), str(r["url"])
        tag = "" if r.get("has_anchor", True) else " [NO-ANCHOR]"
        if cat == "READY_TO_MERGE" and enable_auto_merge:
            cmd = ["gh", "pr", "merge", url, "--auto", "--merge", "--delete-branch"]
            print(f"{'APPLY' if apply else 'DRY-RUN'} merge: {r['repo']}#{r['number']} ({r['age_days']}d){tag} -> {' '.join(cmd)}")
            if apply:
                rc = gh_run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace").returncode
                merged += rc == 0; failures += rc != 0
            else:
                merged += 1
        elif cat == "READY_DRAFT":
            flagged += 1
            print(f"FLAG promote-draft: {r['repo']}#{r['number']} ({r['age_days']}d){tag} -> gh pr ready {url}")
        elif cat in ("STALE_DRAFT_REVIEW", "CONFLICTING", "BEHIND", "CI_BLOCKED"):
            flagged += 1
            action = "pm-review/backlog-check" if cat == "STALE_DRAFT_REVIEW" else "rebase/fix-ci"
            print(f"FLAG {cat.lower()} ({action}): {r['repo']}#{r['number']} ({r['age_days']}d){tag} -> {r['title']}")
    print(f"triage-prs ({'applied' if apply else 'dry-run'}): {merged} auto-merge, {flagged} flagged (no PRs closed), {failures} failure(s)")
    return merged, flagged, failures


def cmd_triage_prs(args: argparse.Namespace) -> int:
    rows = fetch_fleet_prs(_collect_slugs(args.stack_root, args.repo), stale_days=args.older_than_days)
    _, _, failures = run_triage_prs(rows, enable_auto_merge=args.enable_auto_merge, apply=args.apply)
    return 1 if failures else 0


def cmd_worktrees(args: argparse.Namespace) -> int:
    roots = ([("<meta>", args.stack_root)] if args.include_meta else []) + [(m.name, m) for m in registered_members(args.stack_root)]
    findings: list[dict[str, object]] = []; skipped: list[dict[str, object]] = []; seen: set[Path] = set()
    for owner, repo in roots:
        for entry in worktree_entries(repo):
            wt = Path(entry.get("worktree", ""))
            if not wt.is_dir() or wt in seen:
                continue
            seen.add(wt)
            st = scan_worktree_state(wt)
            st["owner"] = owner
            (skipped if st.get("skipped") else findings).append(st) if (st.get("skipped") or st["has_conflict"]) else None
    if args.format == "json":
        print(json.dumps({"scanned_worktrees": len(seen), "conflicted": findings, "skipped": skipped}, indent=2))
    else:
        print(f"# Worktree Conflict Audit ({len(seen)} scanned, {len(findings)} conflicted, {len(skipped)} skipped)\n")
        for f in findings:
            print(f"- `{f['owner']}` `{f['path']}`: ops={f['active_ops']} unmerged={f['unmerged']} markers={f['marker_files']}")
        for s in skipped:
            print(f"- SKIPPED `{s['owner']}` `{s['path']}`: {s['skipped']}")
    return 1 if args.fail_on_conflicts and findings else 0


def cmd_resolve_lock(args: argparse.Namespace) -> int:
    repo = args.repo_path.resolve()
    lock, manifest = repo / "Cargo.lock", repo / "Cargo.toml"
    if not lock.is_file() or not manifest.is_file():
        print(f"error: expected Cargo.toml and Cargo.lock in {repo}", file=sys.stderr)
        return 2
    st = scan_worktree_state(repo)
    unmerged, markers = set(st["unmerged"]), set(st["marker_files"])  # type: ignore[arg-type]
    if "Cargo.lock" not in (unmerged | markers):
        print(f"clean: Cargo.lock in {repo} has no conflict markers or unmerged index state")
        return 0
    if unmerged - {"Cargo.lock"}:
        print(f"refused: other unmerged files exist besides Cargo.lock: {sorted(unmerged - {'Cargo.lock'})}", file=sys.stderr)
        return 2
    cmds = [
        ["git", "-C", str(repo), "checkout", "--ours", "--", "Cargo.lock"],
        ["cargo", "generate-lockfile", "--manifest-path", str(manifest)],
        [sys.executable, str(ROOT / "scripts" / "lockfile.py"), "--check", "--manifest-path", str(manifest)],
    ]
    if not args.apply:
        print(f"resolve-lock (dry-run) for {repo}:\n" + "\n".join("  " + " ".join(c) for c in cmds))
        return 0
    env = {k: v for k, v in os.environ.items() if k not in ("CARGO_NET_OFFLINE", "CARGO_TARGET_DIR")}
    for idx, c in enumerate(cmds):
        proc = subprocess.run(c, cwd=str(repo) if idx == 1 else None, env=env, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            return proc.returncode
    print(f"resolve-lock (applied): {lock} regenerated and verified")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stack-root", type=Path, default=ROOT)
    sub = p.add_subparsers(dest="cmd", required=True)
    fp = sub.add_parser("fleet-prs")
    fp.add_argument("--repo"); fp.add_argument("--all", action="store_true"); fp.add_argument("--stale-days", type=int, default=14)
    fp.add_argument("--format", choices=("md", "json"), default="md"); fp.add_argument("--fail-on-conflicts", action="store_true")
    tp = sub.add_parser("triage-prs")
    tp.add_argument("--repo"); tp.add_argument("--all", action="store_true"); tp.add_argument("--older-than-days", type=int, default=14)
    tp.add_argument("--enable-auto-merge", action="store_true"); tp.add_argument("--apply", action="store_true")
    wt = sub.add_parser("worktrees")
    wt.add_argument("--all", action="store_true"); wt.add_argument("--include-meta", action="store_true")
    wt.add_argument("--format", choices=("md", "json"), default="md"); wt.add_argument("--fail-on-conflicts", action="store_true")
    rl = sub.add_parser("resolve-lock")
    rl.add_argument("repo_path", type=Path); rl.add_argument("--apply", action="store_true")
    args = p.parse_args(argv)
    return {"fleet-prs": cmd_fleet_prs, "triage-prs": cmd_triage_prs, "worktrees": cmd_worktrees, "resolve-lock": cmd_resolve_lock}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
