#!/usr/bin/env python3
"""Tests for atlas-board-lint.py duplicate-id and reference gates.

The duplicate-id gate is the hard gate: an item id is an anchor cited by
ADRs, commits, and claims, so two headings sharing one id make every
inbound reference ambiguous. The gate must recognize every heading form the
board carries — level-2 and level-3, em-dash and hyphen separators — or a
duplicate defined via a form the reference scanner sees but the collision
scanner does not escapes the hard gate.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "atlas-board-lint.py"
_SPEC = importlib.util.spec_from_file_location("atlas_board_lint", SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_lint = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _lint
_SPEC.loader.exec_module(_lint)


class BoardLintUtilTestCase(unittest.TestCase):
    """Base with a per-test temp directory that lives for the test's lifetime."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="atlas-board-lint-")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _board(self, text: str) -> Path:
        path = Path(self._tmp.name) / "backlog.md"
        path.write_text(text, encoding="utf-8", errors="replace")
        return path


class CollisionsTestCase(BoardLintUtilTestCase):
    def test_duplicate_em_dash_heading_is_flagged(self) -> None:
        board = self._board(
            "## ATLAS-AUDIT-001 — first [patch] — in-progress\n"
            "## ATLAS-AUDIT-001 — second [minor] — done\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertIn("ATLAS-AUDIT-001", dupes)
        self.assertEqual(len(dupes["ATLAS-AUDIT-001"]), 2)

    def test_duplicate_hyphen_separated_heading_is_flagged(self) -> None:
        # A hyphen separator (older board era) must not escape the gate.
        board = self._board(
            "## ATLAS-AUDIT-001 - first [patch] - in-progress\n"
            "## ATLAS-AUDIT-001 - second [patch] - done\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertIn("ATLAS-AUDIT-001", dupes)
        self.assertEqual(len(dupes["ATLAS-AUDIT-001"]), 2)

    def test_duplicate_level_three_heading_is_flagged(self) -> None:
        # A `###` sub-heading that defines a duplicate id is invisible to an
        # em-dash-only level-2 match; the gate must still catch it.
        board = self._board(
            "## ATLAS-GMRES-001 — consolidate [major] — closed\n"
            "### ATLAS-GMRES-001 — CORRECTED: owner is athena\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertIn("ATLAS-GMRES-001", dupes)
        self.assertEqual(len(dupes["ATLAS-GMRES-001"]), 2)

    def test_unique_ids_are_not_flagged(self) -> None:
        board = self._board(
            "## ATLAS-AUDIT-001 — first [patch] — in-progress\n"
            "## ATLAS-AUDIT-002 — second [patch] — done\n"
            "### ATLAS-AUDIT-003 — sub-note\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertEqual(dupes, {})

    def test_prose_headings_without_an_id_are_ignored(self) -> None:
        board = self._board("## Not an item — prose\n## ATLAS-AUDIT-001 — one\n")
        dupes = _lint.collisions_across([board])
        self.assertEqual(dupes, {})

    def test_duplicate_member_family_heading_is_flagged(self) -> None:
        # A member board's ids are named after the member, not `ATLAS-`; the
        # hard gate must see them or "all item ids unique" is vacuous there.
        board = self._board(
            "## ATHENA-GITCONFIG-20261113 — first [patch] — todo\n"
            "## ATHENA-GITCONFIG-20261113 — second [patch] — todo\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertIn("ATHENA-GITCONFIG-20261113", dupes)
        self.assertEqual(len(dupes["ATHENA-GITCONFIG-20261113"]), 2)

    def test_distinct_member_family_ids_are_not_flagged(self) -> None:
        board = self._board(
            "## ATHENA-GITCONFIG-20261113 — first [patch] — todo\n"
            "## KWAVERS-CI-PIPELINE-001 — second [patch] — todo\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertEqual(dupes, {})

    def test_main_exits_one_for_a_duplicate_member_family_id(self) -> None:
        self._board(
            "## ATHENA-GITCONFIG-20261113 — first [patch] — todo\n"
            "## ATHENA-GITCONFIG-20261113 — second [patch] — todo\n"
        )
        old_argv = sys.argv
        old_root = _lint.ROOT
        sys.argv = ["atlas-board-lint.py", "--file", "backlog.md"]
        _lint.ROOT = Path(self._tmp.name)
        try:
            rc = _lint.main()
        finally:
            sys.argv = old_argv
            _lint.ROOT = old_root
        self.assertEqual(rc, 1)

    def test_original_specification_appendix_does_not_collide(self) -> None:
        # The board attaches an item's original specification as a second
        # heading under the SAME id. The id still resolves to one item, so
        # this is an appendix, not the anchor ambiguity the gate exists for.
        board = self._board(
            "## ATLAS-DMRI-IO-001 — Rank-generic acquisition-series I/O [minor] — in-progress\n"
            "## ATLAS-DMRI-IO-001 original specification\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertEqual(dupes, {})

    def test_appendix_suffix_must_be_exact(self) -> None:
        # Only the exact `original specification` suffix is exempt; any other
        # trailing text keeps the heading a full item definition.
        board = self._board(
            "## ATLAS-AUDIT-001 — first — in-progress\n"
            "## ATLAS-AUDIT-001 original specification and other matter\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertIn("ATLAS-AUDIT-001", dupes)
        self.assertEqual(len(dupes["ATLAS-AUDIT-001"]), 2)

    def test_appendix_exempt_id_still_collides_with_a_real_duplicate(self) -> None:
        # Exempting the appendix must not blind the gate to a genuine second
        # item reusing the id elsewhere in the board.
        board = self._board(
            "## ATLAS-AUDIT-001 — first — in-progress\n"
            "## ATLAS-AUDIT-001 original specification\n"
            "## ATLAS-AUDIT-001 — a different item — done\n"
        )
        dupes = _lint.collisions_across([board])
        self.assertIn("ATLAS-AUDIT-001", dupes)
        self.assertEqual(len(dupes["ATLAS-AUDIT-001"]), 2)


class NextFreeTestCase(BoardLintUtilTestCase):
    def test_next_free_skips_hyphen_and_level_three_forms(self) -> None:
        board = self._board(
            "## ATLAS-ARCH-001 - first [patch]\n"
            "### ATLAS-ARCH-002 — sub-heading\n"
            "## ATLAS-ARCH-004 — fourth\n"
        )
        suggestion = _lint.next_free_across([board], "ATLAS-ARCH")
        self.assertEqual(suggestion, "ATLAS-ARCH-003")

    def test_next_free_reads_member_family_ids(self) -> None:
        board = self._board(
            "## ATHENA-GITCONFIG-001 — first [patch]\n"
            "## ATHENA-GITCONFIG-002 — second [patch]\n"
        )
        suggestion = _lint.next_free_across([board], "ATHENA-GITCONFIG")
        self.assertEqual(suggestion, "ATHENA-GITCONFIG-003")


class IndexedLayoutTestCase(BoardLintUtilTestCase):
    """Past about forty open items a board moves bodies to
    `backlog/<anchor>.md` with `backlog.md` as their generated index
    (`atlas-board-index.py`); every check must see ids and control
    characters wherever the migration put them."""

    def _item_dir(self) -> Path:
        item_dir = Path(self._tmp.name) / "backlog"
        item_dir.mkdir(exist_ok=True)
        return item_dir

    def test_collisions_across_finds_a_duplicate_id_in_two_item_files(self) -> None:
        item_dir = self._item_dir()
        (item_dir / "a.md").write_text(
            '<a id="a"></a>\n## ATLAS-DUP-100 — first [patch] — todo\n', encoding="utf-8"
        )
        (item_dir / "b.md").write_text(
            '<a id="b"></a>\n## ATLAS-DUP-100 — second [patch] — done\n', encoding="utf-8"
        )
        dupes = _lint.collisions_across([item_dir / "a.md", item_dir / "b.md"])
        self.assertIn("ATLAS-DUP-100", dupes)
        self.assertEqual(len(dupes["ATLAS-DUP-100"]), 2)

    def test_collisions_across_finds_a_duplicate_member_family_id(self) -> None:
        item_dir = self._item_dir()
        (item_dir / "a.md").write_text(
            '<a id="a"></a>\n## ATHENA-GITCONFIG-20261113 — first [patch] — todo\n',
            encoding="utf-8",
        )
        (item_dir / "b.md").write_text(
            '<a id="b"></a>\n## ATHENA-GITCONFIG-20261113 — second [patch] — todo\n',
            encoding="utf-8",
        )
        dupes = _lint.collisions_across([item_dir / "a.md", item_dir / "b.md"])
        self.assertIn("ATHENA-GITCONFIG-20261113", dupes)
        self.assertEqual(len(dupes["ATHENA-GITCONFIG-20261113"]), 2)

    def test_collisions_across_unique_ids_across_files_are_not_flagged(self) -> None:
        item_dir = self._item_dir()
        (item_dir / "a.md").write_text(
            '<a id="a"></a>\n## ATLAS-UNIQ-100 — first [patch] — todo\n', encoding="utf-8"
        )
        (item_dir / "b.md").write_text(
            '<a id="b"></a>\n## ATLAS-UNIQ-101 — second [patch] — todo\n', encoding="utf-8"
        )
        dupes = _lint.collisions_across([item_dir / "a.md", item_dir / "b.md"])
        self.assertEqual(dupes, {})

    def test_next_free_across_scans_every_item_file(self) -> None:
        item_dir = self._item_dir()
        (item_dir / "a.md").write_text("## ATLAS-FAM-001 — one\n", encoding="utf-8")
        (item_dir / "b.md").write_text("## ATLAS-FAM-002 — two\n", encoding="utf-8")
        suggestion = _lint.next_free_across([item_dir / "a.md", item_dir / "b.md"], "ATLAS-FAM")
        self.assertEqual(suggestion, "ATLAS-FAM-003")

    def test_main_finds_duplicate_id_across_item_files(self) -> None:
        item_dir = self._item_dir()
        (item_dir / "a.md").write_text(
            '<a id="a"></a>\n## ATLAS-DUP-200 — first [patch] — todo\n', encoding="utf-8"
        )
        (item_dir / "b.md").write_text(
            '<a id="b"></a>\n## ATLAS-DUP-200 — second [patch] — done\n', encoding="utf-8"
        )
        board = Path(self._tmp.name) / "backlog.md"
        board.write_text(
            '<a id="a"></a>- [ATLAS-DUP-200](backlog/a.md) — first [patch] — todo\n'
            '<a id="b"></a>- [ATLAS-DUP-200](backlog/b.md) — second [patch] — done\n',
            encoding="utf-8",
        )
        old_argv = sys.argv
        old_root = _lint.ROOT
        sys.argv = ["atlas-board-lint.py", "--file", "backlog.md"]
        _lint.ROOT = Path(self._tmp.name)
        try:
            rc = _lint.main()
        finally:
            sys.argv = old_argv
            _lint.ROOT = old_root
        self.assertEqual(rc, 1)

    def test_main_reports_unique_ids_for_a_clean_indexed_board(self) -> None:
        item_dir = self._item_dir()
        (item_dir / "a.md").write_text(
            '<a id="a"></a>\n## ATLAS-CLEAN-100 — first [patch] — todo\n', encoding="utf-8"
        )
        board = Path(self._tmp.name) / "backlog.md"
        board.write_text(
            '<a id="a"></a>- [ATLAS-CLEAN-100](backlog/a.md) — first [patch] — todo\n',
            encoding="utf-8",
        )
        old_argv = sys.argv
        old_root = _lint.ROOT
        sys.argv = ["atlas-board-lint.py", "--file", "backlog.md"]
        _lint.ROOT = Path(self._tmp.name)
        try:
            rc = _lint.main()
        finally:
            sys.argv = old_argv
            _lint.ROOT = old_root
        self.assertEqual(rc, 0)

    def test_main_reports_control_characters_in_an_item_file(self) -> None:
        item_dir = self._item_dir()
        (item_dir / "a.md").write_bytes(
            b'<a id="a"></a>\n## ATLAS-CTRL-100 \xe2\x80\x94 item [patch] \xe2\x80\x94 todo\n'
            b"- Path D:\x07tlas\\repos\n"
        )
        board = Path(self._tmp.name) / "backlog.md"
        board.write_text(
            '<a id="a"></a>- [ATLAS-CTRL-100](backlog/a.md) \u2014 item [patch] \u2014 todo\n',
            encoding="utf-8",
        )
        old_argv = sys.argv
        old_root = _lint.ROOT
        sys.argv = ["atlas-board-lint.py", "--file", "backlog.md"]
        _lint.ROOT = Path(self._tmp.name)
        try:
            rc = _lint.main()
        finally:
            sys.argv = old_argv
            _lint.ROOT = old_root
        self.assertEqual(rc, 1)


class GitStackFixture(unittest.TestCase):
    """A root repository holding a `repos/member` repository, each one commit."""

    GIT_ENV = {
        **os.environ,
        "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
    }

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="atlas-board-lint-hash-")
        self.root = Path(self._tmp.name)
        self.root_hash = self._repo(self.root)
        member = self.root / "repos" / "member"
        member.mkdir(parents=True)
        self.member_hash = self._repo(member)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _git(self, repo: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, capture_output=True,
            text=True, env=self.GIT_ENV,
        ).stdout.strip()

    def _repo(self, path: Path) -> str:
        self._git(path, "init", "-q", "-b", "main")
        (path / "README.md").write_text("fixture\n", encoding="utf-8")
        self._git(path, "add", "README.md")
        self._git(path, "commit", "-q", "-m", "fixture")
        return self._git(path, "rev-parse", "HEAD")


class HashReferenceTestCase(GitStackFixture):
    """Cited commit hashes resolve against the stack's object stores or count."""

    def test_hash_pattern_names_bare_citations_only(self) -> None:
        line = (
            "landed in 0123abc and deadbeef1; defaced facade; run 32026666522; "
            "https://x/commit/0123abcdef00 crate-0123456789abcdef "
            "v1.2.3 build_0123abc `4567abc` #4567abcd"
        )
        self.assertEqual(
            _lint.HASH_PATTERN.findall(line),
            ["0123abc", "deadbeef1", "4567abc", "4567abcd"],
        )

    def test_unresolved_hashes_resolve_across_the_stack(self) -> None:
        board = self.root / "backlog.md"
        board.write_text(
            f"## ATLAS-X-001 - item\n"
            f"- landed in {self.root_hash[:9]} and {self.member_hash[:9]}\n"
            f"- claimed in deadbeef1 and again deadbeef1\n"
            f"- deadbeef1 once more, in an unrelated line\n",
            encoding="utf-8",
        )
        adr = self.root / "docs" / "adr"
        adr.mkdir(parents=True)
        (adr / "0001-x.md").write_text("basis: cafef00d1\n", encoding="utf-8")
        stores = _lint.object_stores(self.root)
        self.assertEqual([p.name for p in stores], [self.root.name, "member"])
        unresolved = _lint.unresolved_hashes(_lint.reference_artifacts(self.root), stores)
        self.assertEqual(
            unresolved,
            {
                "deadbeef1": [("backlog.md", 3), ("backlog.md", 3), ("backlog.md", 4)],
                "cafef00d1": [("0001-x.md", 1)],
            },
        )
        self.assertEqual(_lint.count_unresolved(self.root, stores), 4)

    def test_a_worktree_file_named_like_a_ref_does_not_stop_the_walk(self) -> None:
        """A path named `refs/heads/main` in a store's worktree is not a revision.

        Horae once committed its git directory at the repository root, so
        `refs/heads/main` was both a file and a branch; the walk must still
        resolve hashes rather than stop on git's ambiguity error.
        """
        member = self.root / "repos" / "member"
        decoy = member / "refs" / "heads" / "main"
        decoy.parent.mkdir(parents=True)
        decoy.write_text(f"{self.member_hash}\n", encoding="utf-8")
        (self.root / "backlog.md").write_text(
            f"- landed in {self.member_hash[:9]}\n", encoding="utf-8"
        )
        stores = _lint.object_stores(self.root)
        self.assertEqual(_lint.count_unresolved(self.root, stores), 0)

    def test_snapshot_without_object_store_still_counts_by_content(self) -> None:
        snapshot = self.root / "snapshot"
        (snapshot / "backlog").mkdir(parents=True)
        (snapshot / "CHECKLIST.md").write_text(
            f"- {self.member_hash[:7]} ok\n- 0badbad0 no\n", encoding="utf-8"
        )
        (snapshot / "backlog" / "item.md").write_text("- 0badbad0 no\n", encoding="utf-8")
        self.assertEqual(_lint.object_stores(snapshot), [])
        stores = _lint.object_stores(self.root)
        self.assertEqual(_lint.count_unresolved(snapshot, stores), 2)


class StoreCompletenessTestCase(GitStackFixture):
    """`incomplete_stores` names the stack stores a resolution lacks."""

    GITMODULES = (
        '[submodule "member"]\n\tpath = repos/member\n'
        '\turl = https://example.invalid/member.git\n'
    )

    def _register(self, root: Path) -> None:
        (root / ".gitmodules").write_text(self.GITMODULES, encoding="utf-8")

    def _source_with_history(self) -> Path:
        """A repository of two commits, so a `--depth 1` clone truncates it."""
        source = Path(self._tmp.name) / "source"
        source.mkdir()
        self._repo(source)
        (source / "second.txt").write_text("second\n", encoding="utf-8")
        self._git(source, "add", "second.txt")
        self._git(source, "commit", "-q", "-m", "second")
        return source

    def _shallow_clone(self, source: Path, target: Path) -> None:
        self._git(
            Path(self._tmp.name), "clone", "-q", "--depth", "1",
            source.as_uri(), str(target),
        )

    def test_a_stack_with_every_store_whole_is_complete(self) -> None:
        self._register(self.root)
        self.assertEqual(_lint.incomplete_stores(self.root), [])

    def test_an_uninitialised_member_is_missing(self) -> None:
        self._register(self.root)
        (self.root / "repos" / "member" / ".git").rename(self.root / "member.git")
        self.assertEqual(_lint.incomplete_stores(self.root), ["repos/member"])

    def test_a_git_file_naming_no_git_directory_is_missing(self) -> None:
        self._register(self.root)
        marker = self.root / "repos" / "member" / ".git"
        marker.rename(self.root / "member.git")
        for content in ("a pointer", "gitdir: ../gone", "gitdir: .", "gitdir: .."):
            marker.write_text(content + "\n", encoding="utf-8")
            self.assertEqual(_lint.incomplete_stores(self.root), ["repos/member"], content)

    def test_a_shallow_member_is_incomplete(self) -> None:
        source = self._source_with_history()
        root = Path(self._tmp.name) / "stack"
        root.mkdir()
        self._repo(root)
        self._register(root)
        self._shallow_clone(source, root / "repos" / "member")
        self.assertEqual(_lint.incomplete_stores(root), ["repos/member"])

    def test_a_submodule_style_git_file_is_read_through(self) -> None:
        """A member's `.git` is a file naming its git directory, as in a submodule."""
        source = self._source_with_history()
        root = Path(self._tmp.name) / "stack"
        root.mkdir()
        self._repo(root)
        self._register(root)
        for name, depth in (("member", None), ("other", "1")):
            gitdir = Path(self._tmp.name) / f"{name}.gitdir"
            args = ["clone", "-q", "--separate-git-dir", str(gitdir)]
            args += ["--depth", depth] if depth else []
            self._git(
                Path(self._tmp.name), *args, source.as_uri(),
                str(root / "repos" / name),
            )
            marker = root / "repos" / name / ".git"
            self.assertTrue(marker.is_file())
            # A submodule's marker names its git directory relative to itself.
            relative = os.path.relpath(gitdir, marker.parent).replace(os.sep, "/")
            marker.unlink()  # git marks it hidden on Windows, which refuses a rewrite
            marker.write_text(f"gitdir: {relative}\n", encoding="utf-8")
        self.assertEqual(_lint.incomplete_stores(root), [])
        (root / ".gitmodules").write_text(
            self.GITMODULES + '[submodule "other"]\n\tpath = repos/other\n', encoding="utf-8"
        )
        self.assertEqual(_lint.incomplete_stores(root), ["repos/other"])

    def test_a_linked_worktree_reads_the_shared_shallow_marker(self) -> None:
        """A linked worktree keeps `shallow` in the common git directory."""
        whole = self._source_with_history()
        shallow = Path(self._tmp.name) / "shallow"
        self._shallow_clone(whole, shallow)
        for name, repository, expected in (("whole", whole, []), ("cut", shallow, ["repos/member"])):
            root = Path(self._tmp.name) / name
            root.mkdir()
            self._repo(root)
            self._register(root)
            self._git(repository, "worktree", "add", "-q", "--detach", str(root / "repos" / "member"))
            self.assertTrue((root / "repos" / "member" / ".git").is_file())
            self.assertEqual(_lint.incomplete_stores(root), expected, name)

    def test_a_shallow_root_is_incomplete(self) -> None:
        shallow = Path(self._tmp.name) / "shallow"
        self._shallow_clone(self._source_with_history(), shallow)
        self.assertEqual(_lint.incomplete_stores(shallow), ["shallow"])


class ControlCharacterTestCase(unittest.TestCase):
    """A board line carrying an interpreted escape fails the lint."""

    def test_a_bel_from_an_escaped_windows_path_is_named_by_line(self) -> None:
        with tempfile.TemporaryDirectory(prefix="board-lint-") as temp:
            board = Path(temp) / "backlog.md"
            board.write_bytes(
                b"# Backlog\n\n## ATLAS-X-1 \xe2\x80\x94 Item [patch] \xe2\x80\x94 todo\n"
                b"- Path D:\x07tlas\\repos\r\n"
            )
            found = _lint.control_characters(board)
        self.assertEqual([lineno for lineno, _ in found], [4])
        self.assertIn("\\x07", found[0][1])

    def test_line_endings_and_plain_text_pass(self) -> None:
        with tempfile.TemporaryDirectory(prefix="board-lint-") as temp:
            board = Path(temp) / "backlog.md"
            board.write_bytes(b"# Backlog\r\n\r\n- D:\\atlas\\repos\n")
            self.assertEqual(_lint.control_characters(board), [])

    def test_a_tab_is_an_interpreted_escape(self) -> None:
        with tempfile.TemporaryDirectory(prefix="board-lint-") as temp:
            board = Path(temp) / "backlog.md"
            board.write_bytes(b"- D:\\atlas\target\n")
            self.assertEqual([lineno for lineno, _ in _lint.control_characters(board)], [1])



class BoardSchemaTestCase(unittest.TestCase):
    """Schema defects count per board; aging is reported, not counted."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="atlas-board-schema-")
        self.repo = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_each_schema_defect_counts_once_per_item(self) -> None:
        (self.repo / "backlog.md").write_text(
            '<a id="ATLAS-A-001"></a>\n'
            "## ATLAS-A-001 - ready item - todo\n"
            "- priority: correctness\n"
            "## ATLAS-A-002 - finished item - done\n"
            "- priority: feature\n"
            '<a id="ATLAS-A-003"></a>\n'
            "## ATLAS-A-003 - status in a field\n"
            "- **Status:** blocked\n"
            "## Notes\n"
            "- status: done (prose under a non-item heading)\n",
            encoding="utf-8",
        )
        self.assertEqual(
            _lint.board_schema_counts(self.repo),
            {
                "board_items_outside_status_set": 1,
                "board_items_without_anchor": 1,
                "board_items_without_priority": 1,
                "board_items_without_milestone": 0,
                "board_checklist_files": 0,
            },
        )

    def test_a_labelled_heading_status_reads_its_value(self) -> None:
        (self.repo / "backlog.md").write_text(
            '<a id="ATLAS-D-001"></a>\n'
            "## ATLAS-D-001 - titled - Status: todo\n"
            "- priority: feature\n",
            encoding="utf-8",
        )
        self.assertEqual(
            _lint.board_schema_counts(self.repo)["board_items_outside_status_set"], 0
        )

    def test_a_priority_field_on_a_status_line_counts(self) -> None:
        """`- Status: todo; priority: X` carries the priority; prose does not."""
        (self.repo / "backlog.md").write_text(
            '<a id="ATLAS-E-001"></a>\n'
            "## ATLAS-E-001 - inline fields\n"
            "- Status: todo; priority: tightening; needs: none\n"
            '<a id="ATLAS-E-002"></a>\n'
            "## ATLAS-E-002 - prose mentions the word\n"
            "- Status: todo\n"
            "- outcome: raise the priority: of the render thread\n",
            encoding="utf-8",
        )
        counts = _lint.board_schema_counts(self.repo)
        self.assertEqual(counts["board_items_without_priority"], 1)
        self.assertEqual(counts["board_items_outside_status_set"], 0)

    def test_a_milestone_counts_only_where_a_ladder_exists(self) -> None:
        """Both field spellings land; an item with neither is the one count."""
        (self.repo / "backlog.md").write_text(
            '<a id="ATLAS-M-001"></a>\n'
            "## ATLAS-M-001 - field on its own line\n"
            "- priority: feature\n"
            "- milestone: M-1.0\n"
            '<a id="ATLAS-M-002"></a>\n'
            "## ATLAS-M-002 - bold label\n"
            "- **Milestone:** M-1.0\n"
            "- priority: feature\n"
            '<a id="ATLAS-M-003"></a>\n'
            "## ATLAS-M-003 - no milestone anywhere\n"
            "- priority: feature\n",
            encoding="utf-8",
        )
        # No ladder file yet: a repository with nothing to assign to counts 0.
        self.assertEqual(
            _lint.board_schema_counts(self.repo)["board_items_without_milestone"], 0
        )

        ladder = self.repo / "backlog"
        ladder.mkdir()
        (ladder / "milestones.md").write_text(
            "## M-1.0 — Release one — exit: cargo test\n", encoding="utf-8"
        )
        self.assertEqual(
            _lint.board_schema_counts(self.repo)["board_items_without_milestone"], 1
        )

    def test_a_milestone_on_a_shared_field_line_counts(self) -> None:
        """`- Status: todo; milestone: M-x` carries it; prose does not."""
        (self.repo / "backlog").mkdir()
        (self.repo / "backlog" / "milestones.md").write_text(
            "## M-1.0 — Release one — exit: cargo test\n", encoding="utf-8"
        )
        (self.repo / "backlog.md").write_text(
            '<a id="ATLAS-M-010"></a>\n'
            "## ATLAS-M-010 - inline fields\n"
            "- Status: todo; priority: feature; milestone: M-1.0\n"
            '<a id="ATLAS-M-011"></a>\n'
            "## ATLAS-M-011 - prose mentions the word\n"
            "- priority: feature\n"
            "- outcome: assign a milestone: once the ladder lands\n",
            encoding="utf-8",
        )
        self.assertEqual(
            _lint.board_schema_counts(self.repo)["board_items_without_milestone"], 1
        )

    def test_a_missing_status_and_a_checklist_count(self) -> None:
        (self.repo / "backlog.md").write_text(
            "### ATLAS-B-001 - no status anywhere\n", encoding="utf-8"
        )
        (self.repo / "CHECKLIST.md").write_text("- next\n", encoding="utf-8")
        counts = _lint.board_schema_counts(self.repo)
        self.assertEqual(counts["board_items_outside_status_set"], 1)
        self.assertEqual(counts["board_checklist_files"], 1)

    def test_a_repository_without_a_board_counts_nothing(self) -> None:
        self.assertEqual(
            _lint.board_schema_counts(self.repo),
            {
                "board_items_outside_status_set": 0,
                "board_items_without_anchor": 0,
                "board_items_without_priority": 0,
                "board_items_without_milestone": 0,
                "board_checklist_files": 0,
            },
        )

    def test_aging_reports_old_basis_less_items_only(self) -> None:
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        }

        def git(*args: str) -> None:
            subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                           capture_output=True, env=env)

        git("init", "-q", "-b", "main")
        (self.repo / "backlog.md").write_text(
            "## ATLAS-C-001 - old - todo\n"
            "## ATLAS-C-002 - old but re-validated - todo\n"
            "- basis: 0123abc\n",
            encoding="utf-8",
        )
        git("add", "backlog.md")
        git("commit", "-q", "-m", "board")
        # 2026-03-02T00:00:00Z: 60 days after the commit.
        aged = _lint.aged_items(self.repo, now=1_772_409_600.0)
        self.assertEqual(aged, [("ATLAS-C-001", 60)])


class BoardLadderTestCase(unittest.TestCase):
    """A milestone ladder block is a roadmap record, never a board item."""

    LADDER = (
        '<a id="m-1-0"></a>\n'
        "## M-1.0 — Release one point zero\n"
        "- exit: `cargo nextest run -p x`\n"
        "- Status: bogus\n"
        '<a id="m-release"></a>\n'
        "## M-release — Release\n"
        "- exit: example\n"
    )

    def test_a_version_ladder_heading_is_not_an_item(self) -> None:
        ids = [item["id"] for item in _lint._items_in(self.LADDER.splitlines())]
        self.assertEqual(ids, [])

    def test_a_ladder_body_is_not_read_as_the_item_above_it(self) -> None:
        lines = (
            '<a id="atlas-l-001"></a>\n'
            "## ATLAS-L-001 — real item [patch] — todo\n"
            "- priority: feature\n"
            + self.LADDER
        ).splitlines()
        (item,) = _lint._items_in(lines)
        self.assertEqual(
            (item["id"], item["status"], item["priority_value"]),
            ("ATLAS-L-001", "todo", "feature"),
        )

    def test_ladder_blocks_add_no_schema_defect(self) -> None:
        with tempfile.TemporaryDirectory(prefix="board-lint-ladder-") as temp:
            repo = Path(temp)
            (repo / "backlog.md").write_text(
                self.LADDER
                + '<a id="atlas-l-001"></a>\n'
                "## ATLAS-L-001 — real item [patch] — todo\n"
                "- priority: feature\n",
                encoding="utf-8",
            )
            counts = _lint.board_schema_counts(repo)
        self.assertEqual(
            counts,
            {
                "board_items_outside_status_set": 0,
                "board_items_without_anchor": 0,
                "board_items_without_priority": 0,
                "board_items_without_milestone": 0,
                "board_checklist_files": 0,
            },
        )

    def test_an_item_shaped_m_heading_stays_an_item(self) -> None:
        # A separator or `.` right after the slug is outside it, so it cannot
        # lend an all-caps or all-digit slug the ladder grammar.
        for heading, item_id in (
            ("M-ATLAS-001", "M-ATLAS-001"),
            ("M-053", "M-053"),
            ("M-053.", "M-053"),
            ("M-ATLAS-001.", "M-ATLAS-001"),
            ("M-ATLAS-001--abc", "M-ATLAS-001"),
            ("M-ATLAS-001__x", "M-ATLAS-001"),
            ("M-ABC._x", "M-ABC"),
            ("M-053-.", "M-053"),
        ):
            with self.subTest(heading=heading):
                board = (
                    f'<a id="{heading.lower()}"></a>\n'
                    f"## {heading} — real item [patch] — done\n"
                    "- priority: P1\n"
                )
                ids = [item["id"] for item in _lint._items_in(board.splitlines())]
                self.assertEqual(ids, [item_id])
                with tempfile.TemporaryDirectory(prefix="board-lint-ladder-") as temp:
                    repo = Path(temp)
                    (repo / "backlog.md").write_text(board, encoding="utf-8")
                    counts = _lint.board_schema_counts(repo)
                    rc, out = _run_main(repo, repo / "backlog.md")
                self.assertEqual(counts["board_items_outside_status_set"], 1)
                self.assertEqual(rc, 1, out)
                self.assertIn(item_id, out)

    def test_a_ladder_in_the_linted_board_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="board-lint-ladder-") as temp:
            repo = Path(temp)
            (repo / "backlog.md").write_text(self.LADDER, encoding="utf-8")
            rc, out = _run_main(repo, repo / "backlog.md")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("schema violation", out)


def _run_main(root: Path, board: Path) -> tuple[int, str]:
    """`main()` on `--file board` with `root` as the stack root: (status, stdout)."""
    old_argv, old_root = sys.argv, _lint.ROOT
    sys.argv = ["atlas-board-lint.py", "--file", str(board)]
    _lint.ROOT = root
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            rc = _lint.main()
    finally:
        sys.argv, _lint.ROOT = old_argv, old_root
    return rc, captured.getvalue()


class BoardSchemaGateTestCase(unittest.TestCase):
    """`--file` fails on wrong values and reads only the given board's repository."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="board-lint-gate-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "root"
        self.other = Path(self._tmp.name) / "other"
        self.root.mkdir()
        self.other.mkdir()

    def _lint_other(self, text: str) -> tuple[int, str]:
        (self.other / "backlog.md").write_text(text, encoding="utf-8")
        return _run_main(self.root, self.other / "backlog.md")

    def test_a_shared_anchor_fails_naming_both_items(self) -> None:
        rc, out = self._lint_other(
            '<a id="dup"></a>\n## ZED-001 — first [patch] — todo\n'
            "- priority: feature\n"
            '<a id="dup"></a>\n## ZED-002 — second [patch] — todo\n'
            "- priority: feature\n"
        )
        self.assertEqual(rc, 1)
        self.assertIn('anchor "dup" is shared by ZED-001 (line 2), ZED-002 (line 5)', out)

    def test_a_status_outside_the_set_fails(self) -> None:
        rc, out = self._lint_other(
            '<a id="zed-001"></a>\n## ZED-001 — item [patch] — bogus\n'
            "- priority: feature\n"
        )
        self.assertEqual(rc, 1)
        self.assertIn('ZED-001 (line 2): status "bogus" is outside {blocked, todo}', out)

    def test_a_priority_outside_the_set_fails(self) -> None:
        rc, out = self._lint_other(
            '<a id="zed-001"></a>\n## ZED-001 — item [patch] — todo\n'
            "- Status: todo; priority: P9; needs: none\n"
        )
        self.assertEqual(rc, 1)
        self.assertIn(
            'ZED-001 (line 2): priority "P9" is outside '
            "{architecture, correctness, feature, tightening, verification}",
            out,
        )

    def test_every_priority_in_the_closed_set_passes(self) -> None:
        body = "".join(
            f'<a id="zed-{n}"></a>\n## ZED-{n:03d} — item [patch] — todo\n'
            f"- {field}\n"
            for n, field in enumerate(
                (
                    "priority: correctness",
                    "**priority:** architecture",
                    "Status: todo; priority: verification; needs: none",
                    "priority: feature",
                    "priority: `tightening`",
                ),
                start=1,
            )
        )
        rc, out = self._lint_other(body)
        self.assertEqual(rc, 0, out)

    def test_a_missing_status_or_priority_is_a_count_not_a_failure(self) -> None:
        rc, out = self._lint_other("## ZED-001 — bare item\n")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("schema violation", out)

    def test_the_given_board_is_linted_not_the_stack_root(self) -> None:
        """The root's own defects and citations stay out of an `--file` run."""
        (self.root / "backlog.md").write_text(
            '<a id="r"></a>\n## ROOT-001 — root item [patch] — bogus\n'
            "- priority: P9\n"
            "- cites deadbeef1234567 and cafebabe7654321\n",
            encoding="utf-8",
        )
        rc, out = self._lint_other(
            '<a id="zed-001"></a>\n## ZED-001 — item [patch] — todo\n'
            "- priority: feature\n"
            "- cites abcdef1234567\n"
        )
        self.assertEqual(rc, 0, out)
        self.assertNotIn("ROOT-001", out)
        self.assertNotIn("deadbeef1234567", out)
        self.assertIn("[report] 1 citation(s) of 1 commit hash(es)", out)
        self.assertIn("abcdef1234567  backlog.md:4", out)

    def test_a_non_backlog_file_reports_only_itself(self) -> None:
        (self.root / "backlog.md").write_text(
            "- cites deadbeef1234567\n", encoding="utf-8"
        )
        board = self.other / "board.md"
        board.write_text("- cites abcdef1234567\n", encoding="utf-8")
        rc, out = _run_main(self.root, board)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("deadbeef1234567", out)
        self.assertIn("abcdef1234567  board.md:1", out)


class DuplicateIdLayoutTestCase(unittest.TestCase):
    """The duplicate-id gate reads inline items and per-item files together.

    A member board whose `backlog/` directory holds only `milestones.md` is
    still an inline board; selecting the per-item-file branch on the
    directory's existence alone skipped its inline headings, so a copied item
    printed "all item ids unique" and exited 0.
    """

    FIRST = "## ATLAS-DUP-300 — first [patch] — todo"
    SECOND = "## ATLAS-DUP-300 — second [patch] — todo"
    LADDER = "## M-1.0 — first release\nexit: nothing\n"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="board-lint-layout-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "root"
        self.repo = Path(self._tmp.name) / "repo"
        self.root.mkdir()
        self.repo.mkdir()

    def _item_file(self, name: str, text: str) -> None:
        item_dir = self.repo / "backlog"
        item_dir.mkdir(exist_ok=True)
        (item_dir / name).write_text(text, encoding="utf-8")

    def _lint(self, text: str) -> tuple[int, str]:
        board = self.repo / "backlog.md"
        board.write_text(text, encoding="utf-8")
        return _run_main(self.root, board)

    def _inline_pair(self) -> str:
        return (
            f'<a id="dup-a"></a>\n{self.FIRST}\n- priority: feature\n\n'
            f'<a id="dup-b"></a>\n{self.SECOND}\n- priority: feature\n'
        )

    def _assert_flagged(self, rc: int, out: str, first: str, second: str) -> None:
        self.assertEqual(rc, 1, out)
        self.assertNotIn("all item ids unique", out)
        self.assertIn(": 1 duplicated item id(s)\n", out)
        self.assertIn(
            f"  ATLAS-DUP-300\n    {first}: {self.FIRST}\n    {second}: {self.SECOND}\n"
            "    -> a free id for this family is ATLAS-DUP-001\n",
            out,
        )

    def test_inline_board_flags_a_duplicate_heading(self) -> None:
        rc, out = self._lint(self._inline_pair())
        self._assert_flagged(rc, out, "backlog.md:2", "backlog.md:6")

    def test_inline_board_with_only_milestones_file_flags_a_duplicate_heading(self) -> None:
        self._item_file("milestones.md", self.LADDER)
        rc, out = self._lint(self._inline_pair())
        self._assert_flagged(rc, out, "backlog.md:2", "backlog.md:6")

    def test_inline_board_with_an_empty_backlog_directory_flags_a_duplicate(self) -> None:
        (self.repo / "backlog").mkdir()
        rc, out = self._lint(self._inline_pair())
        self._assert_flagged(rc, out, "backlog.md:2", "backlog.md:6")

    def test_indexed_board_flags_a_duplicate_across_item_files(self) -> None:
        self._item_file("a.md", f'<a id="dup-a"></a>\n{self.FIRST}\n- priority: feature\n')
        self._item_file("b.md", f'<a id="dup-b"></a>\n{self.SECOND}\n- priority: feature\n')
        rc, out = self._lint(
            '<a id="dup-a"></a>- [ATLAS-DUP-300](backlog/a.md) — first [patch] — todo\n'
            '<a id="dup-b"></a>- [ATLAS-DUP-300](backlog/b.md) — second [patch] — todo\n'
        )
        self._assert_flagged(rc, out, "a.md:2", "b.md:2")

    def test_mixed_board_flags_an_inline_item_repeated_in_an_item_file(self) -> None:
        self._item_file("b.md", f'<a id="dup-b"></a>\n{self.SECOND}\n- priority: feature\n')
        rc, out = self._lint(
            f'<a id="dup-a"></a>\n{self.FIRST}\n- priority: feature\n\n'
            '<a id="dup-b"></a>- [ATLAS-DUP-300](backlog/b.md) — second [patch] — todo\n'
        )
        self._assert_flagged(rc, out, "backlog.md:2", "b.md:2")

    def test_unique_inline_ids_beside_milestones_file_pass(self) -> None:
        self._item_file("milestones.md", self.LADDER)
        rc, out = self._lint(
            f'<a id="dup-a"></a>\n{self.FIRST}\n- priority: feature\n\n'
            '<a id="dup-c"></a>\n## ATLAS-DUP-301 — third [patch] — todo\n'
            "- priority: feature\n"
        )
        self.assertEqual(rc, 0, out)
        self.assertIn("backlog.md: all item ids unique\n", out)

    def test_shared_anchor_beside_milestones_file_still_fails(self) -> None:
        self._item_file("milestones.md", self.LADDER)
        rc, out = self._lint(
            '<a id="dup"></a>\n## ATLAS-DUP-310 — first [patch] — todo\n'
            "- priority: feature\n"
            '<a id="dup"></a>\n## ATLAS-DUP-311 — second [patch] — todo\n'
            "- priority: feature\n"
        )
        self.assertEqual(rc, 1, out)
        self.assertIn('anchor "dup" is shared by ATLAS-DUP-310, ATLAS-DUP-311', out)

    def test_next_free_id_counts_inline_items_beside_milestones_file(self) -> None:
        self._item_file("milestones.md", self.LADDER)
        board = self.repo / "backlog.md"
        board.write_text(
            "## ATLAS-FAM-001 — inline one\n## ATLAS-FAM-002 — inline two\n",
            encoding="utf-8",
        )
        old_argv, old_root = sys.argv, _lint.ROOT
        sys.argv = ["atlas-board-lint.py", "--file", str(board), "--next", "ATLAS-FAM"]
        _lint.ROOT = self.root
        captured = io.StringIO()
        try:
            with contextlib.redirect_stdout(captured):
                rc = _lint.main()
        finally:
            sys.argv, _lint.ROOT = old_argv, old_root
        self.assertEqual(rc, 0)
        self.assertEqual(captured.getvalue(), "ATLAS-FAM-003\n")


class LadderLintTestCase(unittest.TestCase):
    """Ladder blocks are counted per broken rule, from the board and manifests."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="atlas-ladder-lint-")
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)

    def _repo(self, board: str, root: str, *members: tuple[str, str], files=None) -> dict[str, int]:
        for stale in filter(Path.is_dir, self.repo.iterdir()):
            shutil.rmtree(stale)
        files = {"backlog.md": board, "Cargo.toml": root, **(files or {})}
        files |= {f"{n}/Cargo.toml": self._package(n, v) for n, v in members}
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_bytes(text if isinstance(text, bytes) else text.encode())
        return {k.removeprefix("ladder_"): v for k, v in _lint.ladder_counts(self.repo).items()}

    @staticmethod
    def _package(name: str, version: str) -> str:
        return f'[package]\nname = "{name}"\nversion = "{version}"\n'

    @staticmethod
    def _block(slug: str, field: str, *exits: str) -> str:
        return f"## M-{slug} — {field} — outcome\n" + "".join(f"- exit: `{e}`\n" for e in exits)

    def test_an_exit_is_exact_only_when_it_names_one_test(self) -> None:
        for command, unscoped in (
            ("cargo +nightly test -p x", True),
            ("FOO=1 cargo test -p x", True),
            ("A=1 B=2 C=3 D=4 timeout 60 cargo test -p x", True),
            ("env FOO=1 cargo test -p x", True),
            ("cargo test -p x some_name", True),
            ("echo cargo test -p x", False),
            ("FOO=1 cargo nextest run -E 'test(=a)'", False),
            ("cargo test -p x some::path -- --exact", False),
            ("cargo test -p x --example demo", False),
            ("cargo nextest run -p x --bench kernel", False),
            ("cargo run -p x --example demo", False),
            ("mdbook test book", False),
        ):
            with self.subTest(command=command):
                self.assertEqual(_lint.unscoped_exit(command), unscoped)

    def test_a_filterset_is_exact_when_every_test_it_selects_is_named(self) -> None:
        for filterset, unscoped in (
            ("test(a) or test(b)", True), ("test(=a) or test(b)", True), ("test(=a) or package(y)", True),
            ("test(=a) or all()", True), ("not test(=a)", True), ("test(=a) | package(y)", True),
            ("package(y) - test(=a)", True), ("package(y) & test(=a) or package(z)", True),
            ("all() & not test(=a)", True), ("test(=a) &", True), ("(test(=a)", True),
            ("test(=exact::path)", False), ("test(=a) or test(=b)", False), ("test(=a) | test(=b)", False),
            ("test(=a) + test(=b)", False), ("test(=a) - test(=b)", False),
            ("binary_id(=apollo-fft::axis_transforms) & test(=axis_result)", False),
            ("package(=athena-hephaestus) and test(=lsqr)", False),
            ("(test(=a) | test(=b)) & package(y)", False), ("test(=a) or test(=b) & package(y)", False),
            ("test(=a) & not package(y)", False), ("all() & test(=a)", False),
        ):
            with self.subTest(filterset=filterset):
                self.assertEqual(_lint.unscoped_exit(f"cargo nextest run -p x --no-tests=fail -E '{filterset}'"), unscoped)

    def test_a_block_counts_once_however_many_exits_break_the_rule(self) -> None:
        board = (
            self._block("a", "0.2.0", "cargo test -p x", "cargo test -p y")
            + self._block("b", "0.3.0", "cargo nextest run -p x -E 'test(=t)'")
            + '<a id="M-c"></a> **M-c** (0.4.0) needs: M-b\n'
            "- exit: pass tests (`cargo test -p x --locked`).\n"
        )
        counts = self._repo(board, self._package("x", "0.1.0"))
        self.assertEqual(counts["exits_unscoped"], 2)

    def test_a_ladder_in_two_files_counts_each_block_once(self) -> None:
        board = self._block("a", "0.5.0") + self._block("b", "0.6.0")
        counts = self._repo(board, '[workspace.package]\nversion = "0.4.0"\n',
                            files={"backlog/milestones.md": board})
        self.assertEqual((len(_lint.ladder_blocks(self.repo)), counts["versions_repeated"]), (2, 0))

    def test_a_version_repeated_for_one_package_counts_once_per_repeat(self) -> None:
        board = self._block("a", "0.5.0") + self._block("b", "0.5.0") + self._block("c", "0.6.0")
        counts = self._repo(board, '[workspace.package]\nversion = "0.4.0"\n')
        self.assertEqual((counts["versions_repeated"], counts["versions_reached"]), (1, 0))

    def test_pre_release_stages_of_one_core_version_are_distinct_targets(self) -> None:
        board = (self._block("alpha", "1.0.0-alpha.1") + self._block("beta", "1.0.0-beta.1")
                 + self._block("rc", "1.0.0-rc.1") + self._block("final", "1.0.0")
                 + self._block("again", "1.0.0-rc.1"))
        counts = self._repo(board, '[workspace.package]\nversion = "0.6.0"\n')
        self.assertEqual((counts["versions_repeated"], counts["versions_reached"]), (1, 0))
        released = self._repo(board, '[workspace.package]\nversion = "1.0.0"\n')
        self.assertEqual(released["versions_reached"], 5)

    def test_a_planned_version_the_manifest_reaches_is_counted_but_not_a_later_one(self) -> None:
        board = self._block("a", "0.4.0") + self._block("b", "0.5.0") + self._block("final", "1.0.0")
        counts = self._repo(board, '[workspace.package]\nversion = "0.4.0"\n')
        self.assertEqual(counts["versions_reached"], 1)

    def test_a_pre_release_manifest_binds_but_ranks_below_its_release(self) -> None:
        board = self._block("a", "0.4.0") + self._block("b", "0.4.1") + self._block("c", "0.5.0")
        for manifest, reached in (("0.4.0-alpha.1+b", 0), ("0.4.1-rc.1", 1), ("0.4.0+b", 1), ("0.5.0-rc.1", 2)):
            root = f'[workspace]\nmembers = ["x", "y"]\n[workspace.package]\nversion = "{manifest}"\n'
            counts = self._repo(board, root, ("x", "0.1.0"), ("y", "0.1.0"))
            with self.subTest(manifest=manifest):
                self.assertEqual((counts["versions_unbound"], counts["versions_reached"]), (0, reached))

    def test_an_unnamed_package_is_unbound_only_where_crates_version_independently(self) -> None:
        board = self._block("a", "0.2.0") + self._block("b", "0.2.0")
        both = ("x", "0.1.0"), ("y", "0.3.0")
        independent = self._repo(board, '[workspace]\nmembers = ["x", "y"]\n', *both)
        self.assertEqual((independent["versions_unbound"], independent["versions_repeated"]), (2, 1))
        named = self._repo(self._block("a", "x 0.1.0") + self._block("b", "y 0.2.0"),
                           '[workspace]\nmembers = ["x", "y"]\n', *both)
        self.assertEqual((named["versions_unbound"], named["versions_reached"]), (0, 2))
        workspace = self._repo(board, '[workspace.package]\nversion = "0.1.0"\n', ("x", "0.1.0"))
        single = self._repo(board, self._package("x", "0.1.0"))
        self.assertEqual((workspace["versions_unbound"], single["versions_unbound"]), (0, 0))

    def test_only_the_root_manifests_workspace_members_are_packages(self) -> None:
        board = self._block("a", "0.11.0") + self._block("b", "0.12.0")
        root = '[workspace]\nmembers = ["."]\n' + self._package("m", "0.10.2")
        stray = {"contracts/d/Cargo.toml": '[workspace]\n' + self._package("d", "0.1.0"),
                 "fuzz/Cargo.toml": self._package("fz", "0.0.1")}
        single = self._repo(board, root, files=stray)
        self.assertEqual((single["versions_unbound"], single["versions_reached"]), (0, 0))
        shared = '[workspace]\nmembers = ["x"]\n[workspace.package]\nversion = "0.4.0"\n'
        nested = {"sub/Cargo.toml": '[workspace.package]\nversion = "9.0.0"\n'}
        override = self._repo(self._block("a", "0.5.0"), shared, ("x", "0.1.0"), files=nested)
        self.assertEqual(override["versions_reached"], 0)
        crates = {f"crates/{n}/Cargo.toml": self._package(n, "0.3.0") for n in ("a", "b", "skip")}
        root = '[workspace]\nmembers = ["crates/*"]\nexclude = ["crates/skip"]\n'
        excluded = self._repo(self._block("a", "skip 0.1.0") + self._block("b", "a 0.1.0"), root, files=crates)
        self.assertEqual((excluded["versions_unbound"], excluded["versions_reached"]), (1, 1))

    def test_a_manifest_cargo_would_reject_is_skipped_not_a_crash(self) -> None:
        board = self._block("a", "0.1.0")
        ill_typed = 'workspace = "x"\n[package]\nname = "a"\nversion = 4\n'
        member = '[workspace]\nmembers = ["b"]\n[package]\nname = "a"\nversion = 4\n'
        counts = (self._repo(board, ill_typed), self._repo(board, member, files={"b/Cargo.toml": b"\xff\xfe"}))
        self.assertEqual([c["versions_unbound"] for c in counts], [0, 0])


if __name__ == "__main__":
    unittest.main()
