#!/usr/bin/env python3
"""Audit and align CI workflows, action pins, caching, and concurrency across Atlas repos."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_pull_request import open_pull_request  # noqa: E402
from atlas_stack import ROOT, git, registered_members  # noqa: E402

CANONICAL_ACTIONS: dict[str, tuple[str, str]] = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
    "actions/setup-python": ("5fda3b95a4ea91299a34e894583c3862153e4b97", "v7.0.0"),
    "actions/cache": ("55cc8345863c7cc4c66a329aec7e433d2d1c52a9", "v6"),
    "Swatinem/rust-cache": ("d1527c8f67ef9af357290475d4af4b0fab8f12e0", "v2.9.3"),
}
REQUIRED_GUARDS = ("lockfile-guard.yml", "semver-gate.yml", "adr-index-guard.yml")
PRIMARY_CI_NAMES = frozenset({"ci.yml", "ci.yaml", "rust-ci.yml", "rust-ci.yaml", "rust.yml", "rust.yaml"})
CACHE_MARKERS = ("Swatinem/rust-cache", "mozilla-actions/sccache-action", "actions/cache")
SHARED_WF_RE = re.compile(r"(ryancinsight/atlas/\.github/workflows/([A-Za-z0-9._-]+)@)([0-9a-f]{40})")
ACTION_PIN_RE = re.compile(r"(?m)^([ \t]*(?:-[ \t]+)?uses:[ \t]*)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([0-9a-f]{40})([ \t]*#[^\r\n]*)?")
CARGO_CMD_RE = re.compile(r"\bcargo\s+(?:check|test|clippy|nextest|build|doc)\b")
PR_TRIGGER_RE = re.compile(r"(?m)^on:[^\n]*pull_request\b|^  pull_request\b")
TOP_CONCURRENCY_RE = re.compile(r"(?m)^concurrency:")
JOBS_RE = re.compile(r"(?m)^jobs:[ \t]*\r?$")


def latest_shared_workflow_shas(root: Path = ROOT, ref: str = "origin/main") -> dict[str, str]:
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return {}
    shas = ((p.name, (git(root, "log", "-n", "1", "--format=%H", ref, "--", f".github/workflows/{p.name}") or "").strip()) for p in sorted(wf_dir.glob("*.y*ml")))
    return {n: s for n, s in shas if re.fullmatch(r"[0-9a-f]{40}", s)}


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def rewrite_shared_workflow_pins(text: str, latest_map: dict[str, str]) -> str:
    def _sub(m: re.Match[str]) -> str:
        prefix, wf_name, sha = m.group(1), m.group(2), m.group(3)
        target = latest_map.get(wf_name)
        return f"{prefix}{target}" if target and sha != target else m.group(0)
    return SHARED_WF_RE.sub(_sub, text)


def rewrite_action_pins(text: str, canonical: dict[str, tuple[str, str]] = CANONICAL_ACTIONS) -> str:
    def _sub(m: re.Match[str]) -> str:
        head, act, sha = m.group(1), m.group(2), m.group(3)
        spec = canonical.get(act)
        if spec is None or sha == spec[0]:
            return m.group(0)
        return f"{head}{act}@{spec[0]} # {spec[1]}"
    return ACTION_PIN_RE.sub(_sub, text)


def ensure_rust_cache_save_if(text: str) -> str:
    eol = _eol(text)
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        m = re.match(r"^([ \t]*)(?:-[ \t]+)?uses:[ \t]*Swatinem/rust-cache@[0-9a-f]{40}", line)
        if not m:
            i += 1
            continue
        base_indent = m.group(1)
        prop_indent = base_indent + "  " if line.lstrip().startswith("-") else base_indent
        j = i + 1
        with_idx: int | None = None
        has_save_if = False
        while j < len(lines):
            nxt = lines[j]
            stripped = nxt.strip()
            if not stripped or stripped.startswith("#"):
                j += 1
                continue
            nxt_indent = nxt[: len(nxt) - len(nxt.lstrip(" \t"))]
            if len(nxt_indent) < len(prop_indent) or nxt.lstrip().startswith("- "):
                break
            if re.match(rf"^{re.escape(prop_indent)}with:[ \t]*$", nxt.rstrip("\r\n")):
                with_idx = j
            if re.match(rf"^{re.escape(prop_indent)}  save-if:", nxt):
                has_save_if = True
            j += 1
        if has_save_if:
            out.extend(lines[i + 1 : j])
        elif with_idx is not None:
            out.extend(lines[i + 1 : with_idx + 1])
            out.append(f"{prop_indent}  save-if: ${{{{ github.ref == 'refs/heads/main' }}}}{eol}")
            out.extend(lines[with_idx + 1 : j])
        else:
            out.append(f"{prop_indent}with:{eol}")
            out.append(f"{prop_indent}  save-if: ${{{{ github.ref == 'refs/heads/main' }}}}{eol}")
            out.extend(lines[i + 1 : j])
        i = j
    return "".join(out)


def ensure_pr_concurrency(text: str, repo_name: str, workflow_stem: str) -> str:
    if TOP_CONCURRENCY_RE.search(text) or not PR_TRIGGER_RE.search(text):
        return text
    jm = JOBS_RE.search(text)
    if not jm:
        return text
    eol = _eol(text)
    block = (
        f"concurrency:{eol}"
        f"  group: {repo_name}-{workflow_stem}-${{{{ github.event_name == 'pull_request' && github.ref || github.sha }}}}{eol}"
        f"  cancel-in-progress: ${{{{ github.event_name == 'pull_request' }}}}{eol}{eol}"
    )
    return text[: jm.start()] + block + text[jm.start() :]


def _read_workflows(repo: Path) -> dict[str, str]:
    wf_dir = repo / ".github" / "workflows"
    return {p.name: p.read_text(encoding="utf-8", errors="replace") for p in sorted(wf_dir.glob("*.y*ml"))} if wf_dir.is_dir() else {}


def audit_member(name: str, workflows: dict[str, str], latest_map: dict[str, str], canonical: dict[str, tuple[str, str]] = CANONICAL_ACTIONS) -> dict[str, object]:
    stale_shared: list[str] = []; seen_guards: set[str] = set(); outdated_actions: list[str] = []
    uncached_ci: list[str] = []; missing_save_if: list[str] = []; missing_conc: list[str] = []
    for wf_name, text in sorted(workflows.items()):
        for m in SHARED_WF_RE.finditer(text):
            target_wf, sha = m.group(2), m.group(3)
            seen_guards.add(target_wf)
            if target_wf in latest_map and sha != latest_map[target_wf]:
                stale_shared.append(f"{wf_name}->{target_wf}@{sha[:8]}")
        for m in ACTION_PIN_RE.finditer(text):
            act, sha = m.group(2), m.group(3)
            if act in canonical and sha != canonical[act][0]:
                outdated_actions.append(f"{wf_name}:{act}@{sha[:8]}")
        if wf_name in PRIMARY_CI_NAMES and CARGO_CMD_RE.search(text) and not any(k in text for k in CACHE_MARKERS):
            uncached_ci.append(wf_name)
        if ensure_rust_cache_save_if(text) != text:
            missing_save_if.append(wf_name)
        if PR_TRIGGER_RE.search(text) and not TOP_CONCURRENCY_RE.search(text):
            missing_conc.append(wf_name)
    missing = [g for g in REQUIRED_GUARDS if g not in seen_guards]
    if "crates-publish-pending.yml" in seen_guards and not any(
        "ryancinsight/atlas/.github/actions/crates-identity@" in text
        for text in workflows.values()
    ):
        missing.append("release-identity.yml")
    return {
        "member": name, "stale_shared_workflows": sorted(set(stale_shared)),
        "missing_guard_workflows": missing,
        "outdated_actions": sorted(set(outdated_actions)), "uncached_cargo_ci": sorted(set(uncached_ci)),
        "rust_cache_missing_save_if": sorted(set(missing_save_if)), "missing_concurrency": sorted(set(missing_conc)),
    }


def _rewrite_one(name: str, wf_name: str, text: str, args: argparse.Namespace, latest_map: dict[str, str]) -> str:
    # Keep release credentials, routing and shared pins out of general CI sync.
    if wf_name in {"rust-release.yml", "rust-release.yaml", "release-identity.yml"}:
        return text
    if args.include_shared_workflows:
        text = rewrite_shared_workflow_pins(text, latest_map)
    if args.include_actions:
        text = rewrite_action_pins(text)
    if args.include_cache_save_if:
        text = ensure_rust_cache_save_if(text)
    if args.include_concurrency:
        text = ensure_pr_concurrency(text, name, Path(wf_name).stem)
    return text


def _member_slug_and_default(repo: Path) -> tuple[str, str, str]:
    url = (git(repo, "remote", "get-url", "origin") or "").strip()
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", url)
    if not m:
        raise RuntimeError(f"cannot parse GitHub slug from origin URL: {url!r}")
    default = (git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "origin/main").strip().split("/", 1)[-1]
    return m.group(1), default, (git(repo, "rev-parse", f"origin/{default}") or "").strip()


def _gh_json(*argv: str, payload: dict[str, object] | None = None) -> dict[str, object]:
    proc = subprocess.run(["gh", "api", *argv], input=json.dumps(payload) if payload is not None else None, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def _open_pr_for_member(repo: Path, updates: dict[str, str], branch: str, *, pr_opener=open_pull_request, api_json=_gh_json) -> tuple[str | None, str | None]:
    slug, default, base_sha = _member_slug_and_default(repo)
    base_commit = api_json(f"repos/{slug}/git/commits/{base_sha}")
    tree_items = [
        {"path": rel, "mode": "100644", "type": "blob", "sha": api_json("-X", "POST", f"repos/{slug}/git/blobs", payload={"content": content, "encoding": "utf-8"})["sha"]}
        for rel, content in sorted(updates.items())
    ]
    new_tree = api_json("-X", "POST", f"repos/{slug}/git/trees", payload={"base_tree": base_commit["tree"]["sha"], "tree": tree_items})
    new_commit = api_json("-X", "POST", f"repos/{slug}/git/commits", payload={"message": "ci: align Atlas workflows, action pins, caching, and concurrency", "tree": new_tree["sha"], "parents": [base_sha]})
    try:
        api_json("-X", "PATCH", f"repos/{slug}/git/refs/heads/{branch}", payload={"sha": new_commit["sha"], "force": True})
    except subprocess.CalledProcessError:
        api_json("-X", "POST", f"repos/{slug}/git/refs", payload={"ref": f"refs/heads/{branch}", "sha": new_commit["sha"]})
    res = pr_opener(base=default, head=branch, repo=slug, title="ci: align shared workflows, action pins, cache save-if, and concurrency", body="Automated alignment from `scripts/atlas-ci-align.py`.")
    return res.url, res.failure


def _select_members(root: Path, member: str | None) -> list[Path]:
    members = registered_members(root)
    return [m for m in members if m.name == member] if member else members


def cmd_audit(args: argparse.Namespace) -> int:
    latest_map = latest_shared_workflow_shas(args.stack_root)
    rows = [audit_member(m.name, _read_workflows(m), latest_map) for m in _select_members(args.stack_root, args.member)]
    has_drift = any(any(r[k] for k in r if k != "member") for r in rows)
    if args.format == "json":
        print(json.dumps({"latest_shared_workflows": latest_map, "repos": rows}, indent=2))
    else:
        print("# Atlas CI Alignment Audit\n\n| Member | Stale WFs | Missing Guards | Old Actions | Uncached CI | No save-if | No Concurrency |\n|---|---:|---:|---:|---:|---:|---:|")
        for r in rows:
            print(f"| `{r['member']}` | {len(r['stale_shared_workflows'])} | {len(r['missing_guard_workflows'])} | {len(r['outdated_actions'])} | {len(r['uncached_cargo_ci'])} | {len(r['rust_cache_missing_save_if'])} | {len(r['missing_concurrency'])} |")
    return 1 if args.fail_on_drift and has_drift else 0


def cmd_sync(args: argparse.Namespace) -> int:
    if not any((args.include_shared_workflows, args.include_actions, args.include_cache_save_if, args.include_concurrency)):
        args.include_shared_workflows = args.include_actions = args.include_cache_save_if = args.include_concurrency = True
    latest_map = latest_shared_workflow_shas(args.stack_root)
    changed_files = 0
    prs_opened = 0
    failures = 0
    for m in _select_members(args.stack_root, args.member):
        if args.open_prs:
            _, default, _ = _member_slug_and_default(m)
            listing = git(m, "ls-tree", "--name-only", f"origin/{default}", ".github/workflows") or ""
            wfs = {
                Path(p).name: git(m, "show", f"origin/{default}:{p}") or ""
                for p in listing.splitlines() if p.endswith((".yml", ".yaml"))
            }
        else:
            wfs = _read_workflows(m)
        updates: dict[str, str] = {}
        for wf_name, text in sorted(wfs.items()):
            new_text = _rewrite_one(m.name, wf_name, text, args, latest_map)
            if new_text != text:
                rel = f".github/workflows/{wf_name}"
                updates[rel] = new_text
                diff = "".join(difflib.unified_diff(text.splitlines(True), new_text.splitlines(True), f"a/{m.name}/{rel}", f"b/{m.name}/{rel}"))
                sys.stdout.write(diff)
                if args.apply and not args.open_prs:
                    (m / rel).write_text(new_text, encoding="utf-8", newline="")
        changed_files += len(updates)
        if args.open_prs and updates:
            url, err = _open_pr_for_member(m, updates, args.branch)
            failures += bool(err)
            prs_opened += not err
            print(f"{m.name}: FAILED {err}" if err else f"{m.name}: PR {url}", file=sys.stderr if err else sys.stdout)
    mode = "open-prs" if args.open_prs else ("applied" if args.apply else "dry-run")
    print(f"ci-align sync ({mode}): {changed_files} file(s), {prs_opened} PR(s), {failures} failure(s)")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stack-root", type=Path, default=ROOT)
    sub = p.add_subparsers(dest="cmd", required=True)
    au = sub.add_parser("audit")
    for flag in ("--member",):
        au.add_argument(flag)
    au.add_argument("--all", action="store_true"); au.add_argument("--format", choices=("md", "json"), default="md"); au.add_argument("--fail-on-drift", action="store_true")
    sy = sub.add_parser("sync")
    sy.add_argument("--member"); sy.add_argument("--all", action="store_true"); sy.add_argument("--branch", default="ci/atlas-ci-align")
    for flag in ("--include-shared-workflows", "--include-actions", "--include-cache-save-if", "--include-concurrency", "--apply", "--open-prs"):
        sy.add_argument(flag, action="store_true")
    args = p.parse_args(argv)
    return cmd_audit(args) if args.cmd == "audit" else cmd_sync(args)


if __name__ == "__main__":
    raise SystemExit(main())
