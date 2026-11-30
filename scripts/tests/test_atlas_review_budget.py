#!/usr/bin/env python3
"""Tests for the review budget: changed lines per commit and per pull request."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_atlas_artifact_budget import GIT_ENV, SCRIPT, _git, _repo, budget


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _block(tag: str, count: int, start: int = 0) -> str:
    return "".join(f"{tag} statement number {i} with padding\n" for i in range(start, start + count))


def _commit(root: Path, message: str, trailer: str | None = None) -> str:
    _git(root, "add", "-A")
    paragraphs = [message] + ([trailer] if trailer else [])
    _git(root, "commit", "-q", "--allow-empty", *[a for p in paragraphs for a in ("-m", p)])
    return _git(root, "rev-parse", "HEAD").strip()


class ReviewBudgetTest(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        _repo(self.root)
        _write(self.root, "README.md", "fixture\n")
        self.base = _commit(self.root, "base")

    def _lines(self, rev: str) -> tuple[int, str | None]:
        return budget.commit_changed_lines(self.root, rev)

    def test_commit_over_the_budget_fails_and_the_budget_itself_passes(self) -> None:
        _write(self.root, "src/a.rs", _block("a", 401))
        over = _commit(self.root, "over")
        _write(self.root, "src/b.rs", _block("b", 400))
        exact = _commit(self.root, "exact")
        self.assertEqual(self._lines(over), (401, None))
        self.assertEqual(self._lines(exact), (400, None))
        failures = budget.review_failures(self.root, self.base, exact, "commits")
        self.assertEqual(failures, [f"{over[:10]}: 401 changed lines"])

    def test_a_block_moved_between_files_costs_nothing(self) -> None:
        moved = _block("moved", 401)
        _write(self.root, "src/a.rs", _block("keep", 5) + moved + _block("tail", 5))
        _write(self.root, "src/b.rs", _block("other", 5))
        before = _commit(self.root, "seed")
        _write(self.root, "src/a.rs", _block("keep", 5) + _block("tail", 5))
        _write(self.root, "src/b.rs", _block("other", 5) + moved)
        move = _commit(self.root, "move")
        numstat = _git(self.root, "diff", "--numstat", before, move).splitlines()
        self.assertEqual(sum(int(n) for row in numstat for n in row.split()[:2]), 802)
        self.assertEqual(self._lines(move), (0, None))

    def test_lockfiles_snapshots_and_marked_generated_files_are_left_out(self) -> None:
        _write(self.root, ".gitattributes", "gen/** linguist-generated\n")
        _write(self.root, "Cargo.lock", _block("lock", 500))
        _write(self.root, "tests/snapshots/x.snap", _block("snap", 500))
        _write(self.root, "gen/surface.json", _block("gen", 500))
        _write(self.root, "src/c.rs", _block("c", 3))
        self.assertEqual(self._lines(_commit(self.root, "mixed")), (1 + 3, None))

    def test_a_merge_counts_its_combined_diff(self) -> None:
        _write(self.root, "f.txt", _block("shared", 10))
        _commit(self.root, "seed")
        trunk = _git(self.root, "branch", "--show-current").strip()
        _git(self.root, "switch", "-q", "-c", "side")
        _write(self.root, "f.txt", _block("shared", 4) + "side five\n" + _block("shared", 5, 5))
        _commit(self.root, "side")
        _git(self.root, "switch", "-q", trunk)
        _write(self.root, "f.txt", _block("shared", 4) + "main five\n" + _block("shared", 5, 5))
        _commit(self.root, "main")
        subprocess.run(["git", "-C", str(self.root), "merge", "-q", "side"], env=GIT_ENV, capture_output=True)
        _write(self.root, "f.txt", _block("shared", 4) + "merged five\n" + _block("shared", 5, 5))
        merge = _commit(self.root, "merge")
        self.assertEqual(self._lines(merge), (3, None))

    def test_a_transform_trailer_exempts_the_commit_and_the_label_the_pull_request(self) -> None:
        _write(self.root, "t.rs", _block("gen", 500))
        transform = _commit(self.root, "mechanical", "Transform: sed -i s/a/b/ t.rs")
        _write(self.root, "t.rs", _block("gen", 485) + _block("edit", 15, 485))
        edit = _commit(self.root, "edit")
        self.assertEqual(self._lines(transform), (0, "Transform trailer"))
        self.assertEqual(budget.review_failures(self.root, self.base, edit, "commits"), [])
        counted = budget.pull_request_changed_lines(self.root, self.base, edit, False)
        exempt = budget.pull_request_changed_lines(self.root, self.base, edit, True)
        self.assertEqual((counted, exempt), ((500, None), (30, None)))
        self.assertEqual(
            budget.review_failures(self.root, self.base, edit, "pr", labels=("judge-required",)), [])
        self.assertEqual(
            budget.review_failures(self.root, self.base, edit, "pr", labels=("other",)),
            ["pull request: 500 changed lines"])

    def test_board_only_changes_are_exempt_but_a_mixed_commit_counts_all(self) -> None:
        _write(self.root, "backlog.md", _block("item", 600))
        _write(self.root, "backlog/item-1.md", _block("body", 50))
        self.assertEqual(self._lines(_commit(self.root, "board")), (0, "board-only"))
        _write(self.root, "gap_audit.md", _block("risk", 600))
        _write(self.root, "src/d.rs", _block("d", 10))
        self.assertEqual(self._lines(_commit(self.root, "mixed")), (610, None))

    def test_a_rescue_branch_is_skipped_and_other_branches_are_not(self) -> None:
        _write(self.root, "src/a.rs", _block("a", 401))
        tip = _commit(self.root, "over")
        for ref in ("rescue/repo-tree-branch", "refs/heads/rescue/x"):
            self.assertEqual(budget.review_failures(self.root, self.base, tip, "commits", ref), [])
        self.assertEqual(
            len(budget.review_failures(self.root, self.base, tip, "commits", "feat/x")), 1)

    def test_commits_inside_the_budget_can_total_over_it_for_the_pull_request(self) -> None:
        for name in "abc":
            _write(self.root, f"src/{name}.rs", _block(name, 150))
            tip = _commit(self.root, name)
        self.assertEqual(budget.review_failures(self.root, self.base, tip, "commits"), [])
        self.assertEqual(
            budget.review_failures(self.root, self.base, tip, "pr"),
            ["pull request: 450 changed lines"])

    def test_user_colour_and_attribute_configuration_does_not_change_the_count(self) -> None:
        moved = _block("moved", 30)
        _write(self.root, "a.rs", _block("keep", 5) + moved)
        _write(self.root, "b.rs", _block("other", 5))
        _commit(self.root, "seed")
        _write(self.root, "a.rs", _block("keep", 5))
        _write(self.root, "b.rs", _block("other", 5) + moved + _block("fresh", 40))
        tip = _commit(self.root, "move and add")
        attributes = Path(self._temporary.name) / "user.attributes"
        attributes.write_text("*.rs linguist-generated\n", encoding="utf-8")
        configuration = Path(self._temporary.name) / "user.gitconfig"
        configuration.write_text(
            "[color \"diff\"]\n\tnew = blue\n\told = yellow\n\tnewMoved = green\n"
            "[diff]\n\tnoprefix = true\n\trenames = copies\n\twsErrorHighlight = all\n"
            f"[core]\n\tattributesFile = {attributes.as_posix()}\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(configuration)}):
            self.assertEqual(self._lines(tip), (40, None))

    def test_the_command_exits_one_over_budget_and_zero_inside_it(self) -> None:
        _write(self.root, "src/a.rs", _block("a", 401))
        tip = _commit(self.root, "over")

        def run(*extra: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, str(SCRIPT), "review", "--root", str(self.root),
                 "--base", self.base, "--rev", tip, *extra],
                capture_output=True, text=True, env=GIT_ENV)

        over = run()
        self.assertEqual(over.returncode, 1, over.stderr)
        self.assertIn(f"FAIL {tip[:10]}: 401 changed lines, over the 400-line review budget", over.stdout)
        self.assertEqual(run("--review-budget", "401").returncode, 0)
        self.assertEqual(run("--scope", "pr").returncode, 1)


if __name__ == "__main__":
    unittest.main()
