"""Unit tests for scripts/atlas-conflict-guard.py."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).resolve().parents[1] / "atlas-conflict-guard.py"
SPEC = importlib.util.spec_from_file_location("atlas_conflict_guard", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
guard = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = guard
SPEC.loader.exec_module(guard)


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=T", "-c", "user.email=t@e.invalid", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=check,
    )


class GraphqlAndTriageTests(unittest.TestCase):
    def test_batches_classifies_and_pm_safe_triages_prs(self) -> None:
        now = dt.datetime(2026, 12, 29, tzinfo=dt.timezone.utc)
        old_ts, fresh_ts = "2026-12-01T00:00:00Z", "2026-12-28T00:00:00Z"
        queries: list[str] = []

        def pr_node(num: int, title: str, head: str, mergeable: str, state: str, upd: str, draft: bool, auto: bool, rollup: str | None) -> dict:
            commits = {"nodes": [{"commit": {"statusCheckRollup": {"state": rollup}}}]} if rollup else {"nodes": []}
            return {"number": num, "title": title, "url": f"u{num}", "headRefName": head, "mergeable": mergeable, "mergeStateStatus": state, "updatedAt": upd, "isDraft": draft, "autoMergeRequest": {"enabledAt": fresh_ts} if auto else None, "commits": commits}

        def fake_gh(argv: list[str], **kwargs):
            queries.append(argv[-1])
            nodes = [
                pr_node(1, "conf", "fix/untracked", "CONFLICTING", "DIRTY", fresh_ts, False, False, None),
                pr_node(2, "ready #42", "feat/42", "MERGEABLE", "CLEAN", fresh_ts, False, False, "SUCCESS"),
                pr_node(3, "behind", "b3", "MERGEABLE", "BEHIND", fresh_ts, False, False, None),
                pr_node(4, "red", "b4", "MERGEABLE", "BLOCKED", fresh_ts, False, False, "FAILURE"),
                pr_node(5, "old draft", "wip/no-id", "MERGEABLE", "BLOCKED", old_ts, True, False, "FAILURE"),
                pr_node(6, "armed", "b6", "MERGEABLE", "CLEAN", fresh_ts, False, True, None),
                pr_node(7, "green draft ATLAS-9", "feat/d", "MERGEABLE", "CLEAN", old_ts, True, False, "SUCCESS"),
            ]
            return SimpleNamespace(returncode=0, stdout=json.dumps({"data": {"r0": {"nameWithOwner": "org/r0", "pullRequests": {"nodes": nodes}}}}), stderr="")

        rows = guard.fetch_fleet_prs([f"org/r{i}" for i in range(12)], stale_days=14, now=now, gh_run=fake_gh)
        self.assertEqual(len(queries), 2)
        by_num = {r["number"]: r for r in rows[:7]}
        self.assertEqual([by_num[i]["category"] for i in range(1, 8)], ["CONFLICTING", "READY_TO_MERGE", "BEHIND", "CI_BLOCKED", "STALE_DRAFT_REVIEW", "CLEAN", "READY_DRAFT"])
        self.assertFalse(by_num[5]["has_anchor"])
        self.assertTrue(by_num[7]["has_anchor"])

        called: list[list[str]] = []

        def fake_exec(argv: list[str], **kwargs):
            called.append(argv)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.assertEqual(guard.run_triage_prs(rows[:7], enable_auto_merge=True, apply=False, gh_run=fake_exec), (1, 5, 0))
        self.assertEqual(called, [])
        self.assertEqual(guard.run_triage_prs(rows[:7], enable_auto_merge=True, apply=True, gh_run=fake_exec), (1, 5, 0))
        self.assertEqual(len(called), 1)
        self.assertEqual(called[0][:3], ["gh", "pr", "merge"])
        self.assertIn("--auto", called[0])
        self.assertNotIn("close", called[0])


class MarkerAndWorktreeTests(unittest.TestCase):
    def test_conflict_marker_detection_avoids_markdown_false_positives(self) -> None:
        self.assertFalse(guard.has_conflict_markers("# Title\n=======\nNormal markdown underline\n"))
        self.assertFalse(guard.has_conflict_markers("<<<<<<< HEAD\nno terminator here\n"))
        self.assertTrue(guard.has_conflict_markers("a\n<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> branch\n"))

    def test_detects_merge_conflict_and_dry_run_resolve_lock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
            (repo / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8")
            (repo / "Cargo.lock").write_text('version = 4\nline = "base"\n', encoding="utf-8")
            _git(repo, "add", "-A"); _git(repo, "commit", "-m", "base")
            self.assertEqual(guard.main(["resolve-lock", str(repo)]), 0)
            _git(repo, "checkout", "-b", "side")
            (repo / "Cargo.lock").write_text('version = 4\nline = "side"\n', encoding="utf-8")
            _git(repo, "commit", "-am", "side")
            _git(repo, "checkout", "main")
            (repo / "Cargo.lock").write_text('version = 4\nline = "main"\n', encoding="utf-8")
            _git(repo, "commit", "-am", "main")
            self.assertNotEqual(_git(repo, "merge", "side", check=False).returncode, 0)
            st = guard.scan_worktree_state(repo)
            self.assertTrue(st["has_conflict"])
            self.assertIn("MERGE_HEAD", st["active_ops"])
            self.assertIn("Cargo.lock", st["unmerged"])
            self.assertIn("Cargo.lock", st["marker_files"])
            before = (repo / "Cargo.lock").read_text(encoding="utf-8")
            self.assertEqual(guard.main(["resolve-lock", str(repo)]), 0)
            self.assertEqual((repo / "Cargo.lock").read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
