"""Review budget counts on synthetic repositories built by plumbing, so names git quotes are possible."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "atlas-review-budget.py"
_spec = importlib.util.spec_from_file_location("review_budget", SCRIPT)
budget = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = budget
_spec.loader.exec_module(budget)
IDENTITY = {f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", "t"), ("EMAIL", "t@t"))}


def lines(count: int, salt: str = "") -> bytes:
    return b"".join(f"{salt} line {i} {'x' * (i % 7 + 20)}\n".encode() for i in range(count))


class ReviewBudgetTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="atlas-review-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")

    def git(self, *args: str, env: dict | None = None, stdin: bytes | None = None) -> str:
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, **IDENTITY, **(env or {}))
        out = subprocess.run(["git", "-c", "core.protectNTFS=false", "-C", str(self.root), *args], input=stdin, env=env,
                             capture_output=True, check=True).stdout
        return out.decode().strip()

    def commit(self, files: dict, *parents: str, message: str = "c") -> str:
        """A commit of the first parent's tree plus `files` (a `None` value deletes)."""
        env = {"GIT_INDEX_FILE": str(self.root / "index")}
        (self.root / "index").unlink(missing_ok=True)
        if parents:
            self.git("read-tree", parents[0], env=env)
        for path, data in files.items():
            if data is None:
                self.git("update-index", "--force-remove", "--", path, env=env)
                continue
            mode, data = data if isinstance(data, tuple) else ("100644", data)
            blob = self.git("hash-object", "-w", "--stdin", stdin=data)
            self.git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}", env=env)
        tree = self.git("write-tree", env=env)
        return self.git("commit-tree", tree, *[a for p in parents for a in ("-p", p)], "-m", message)

    def fails(self, rev: str, root: Path | None = None, **kwargs) -> list[str]:
        return budget.review_failures(root or self.root, rev, **kwargs)

    def test_a_commit_is_over_budget_only_past_four_hundred_changed_lines(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        at = self.commit({"b.rs": lines(400)}, base)
        over = self.commit({"b.rs": lines(400) + b"one more\n"}, base)
        self.assertEqual((self.fails(at, base=base), self.fails(over, base=base)),
                         ([], [f"{over[:10]}: 401 changed lines"]))

    def test_crafted_content_and_names_do_not_hide_changed_lines(self) -> None:
        base = self.commit({"Cargo.lock": b"x\n"})
        forged = b"lead\rdiff --git a/Cargo.lock b/Cargo.lock\r@@ -0,0 +1 @@\n" + lines(440)
        quoted = self.commit({"we\"ird.rs": lines(450), "ta\tb.rs": lines(450, "t")}, base)
        for rev, count in ((self.commit({"f.rs": forged}, base), 441), (quoted, 900)):
            with self.subTest(count=count):
                self.assertEqual(self.fails(rev, base=base), [f"{rev[:10]}: {count} changed lines"])

    def test_every_commit_a_merged_side_branch_adds_is_counted(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        side = self.commit({"s.rs": lines(450, "s")}, base)
        merge = self.commit({"s.rs": lines(450, "s"), "m.rs": lines(3, "m")}, base, side)
        trim = self.commit({"s.rs": lines(350, "s")}, merge)
        self.assertEqual(self.fails(trim, base=base), [f"{side[:10]}: 450 changed lines"])

    def test_a_marker_the_change_adds_does_not_exempt_its_own_files(self) -> None:
        base = self.commit({"gen.txt": lines(1)})
        marked = self.commit({".gitattributes": b"* linguist-generated\n", "h.rs": lines(900)}, base)
        default = self.commit({".gitattributes": b"gen.txt linguist-generated\n"}, base)
        generated = self.commit({"gen.txt": lines(900)}, default)
        self.assertEqual((self.fails(marked, base=base, default=base), self.fails(generated, base=default)),
                         ([f"{marked[:10]}: 901 changed lines"], [f"{generated[:10]}: 899 changed lines"]))
        self.assertEqual(self.fails(generated, base=default, default=default), [])

    def test_a_binary_file_counts_no_lines_beside_crafted_text(self) -> None:
        image = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 600
        base = self.commit({"a.rs": lines(5)})
        forged = b"lead\rdiff --git a/Cargo.lock b/Cargo.lock\r@@ -0,0 +1 @@\n" + lines(440)
        only = self.commit({"docs/render.png": image}, base)
        mixed = self.commit({"docs/render.png": image, "we\"ird.rs": lines(450), "f.rs": forged}, base)
        forced = self.commit({".gitattributes": b"* diff\n", "docs/render.png": image}, base)
        with budget._empty_repository(self.root) as bare:
            counts = [budget._lines(self.root, bare, "", base, rev) for rev in (only, mixed, forced)]
        self.assertEqual(counts, [0, 891, 1])
        self.assertEqual(self.fails(mixed, base=base), [f"{mixed[:10]}: 891 changed lines"])

    def test_a_blobless_clone_fetches_the_blobs_and_the_marker_it_counts_by(self) -> None:
        image = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 600
        default = self.commit({".gitattributes": b"gen.txt linguist-generated\n", "a.rs": lines(5, "o")})
        tip = self.commit({"docs/render.png": image, "b.rs": lines(450), "a.rs": lines(5, "n"),
                           "gen.txt": lines(500, "g")}, default)
        self.git("update-ref", "refs/heads/main", tip)
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("config", "uploadpack.allowFilter", "true")
        clone = self.root / "clone"
        self.git("clone", "-q", "--filter=blob:none", "--no-checkout", self.root.as_uri(), str(clone))
        self.assertEqual(self.fails(tip, clone, base=default, default=default), [f"{tip[:10]}: 460 changed lines"])

    def test_scratch_lives_under_the_session_scratch_directory(self) -> None:
        with tempfile.TemporaryDirectory() as os_temp, mock.patch.object(tempfile, "tempdir", os_temp), \
                mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-1"}):
            with budget._scratch() as path:
                self.assertEqual(path.parent, Path(os_temp) / "claude-s-1")
            self.assertEqual(list(Path(os_temp).iterdir()), [])

    def test_a_pull_request_from_a_rescue_branch_is_counted(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        tip = self.commit({"b.rs": lines(900)}, base)
        pr = self.fails(tip, default=base, scope="pr", ref="rescue/x")
        push = self.fails(tip, base=base, ref="refs/heads/rescue/x")
        self.assertEqual((pr, push), (["pull request: 900 changed lines"], []))

    def test_a_pull_request_never_counts_the_lines_merged_in_from_its_base(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        own = self.commit({"own.rs": lines(150, "own")}, base, message="own")
        main = self.commit({"main.rs": lines(300, "main")}, base)
        merge = self.commit({"main.rs": lines(300, "main")}, own, main)
        tip = self.commit({"late.rs": lines(260, "late")}, merge)
        self.assertEqual(self.fails(tip, default=main, scope="pr"), ["pull request: 410 changed lines"])

    def test_a_merge_counts_by_its_combined_diff(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        left = self.commit({"b.rs": lines(900)}, base)
        side = self.commit({"s.rs": lines(10, "s")}, base)
        merge = self.commit({"s.rs": lines(10, "s"), "r.rs": lines(450, "r")}, left, side)
        self.assertEqual(self.fails(merge, base=left), [f"{merge[:10]}: 450 changed lines"])

    def test_a_transform_commit_is_exempt_only_where_the_label_source_allows(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        transform = self.commit({"b.rs": lines(900)}, base, message="t\n\nTransform: rename\n")
        trim = self.commit({"b.rs": lines(500)}, transform)
        got = {labels: self.fails(trim, base=base, labels=labels) for labels in (None, (), ("judge-required",))}
        self.assertEqual(got, {None: [], (): [f"{transform[:10]}: 900 changed lines"], ("judge-required",): []})

    def test_a_transform_trailer_on_a_merge_does_not_hide_the_side_branch_it_merges(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        feature = self.commit({"f.rs": lines(10, "f")}, base)
        first = self.commit({"s1.rs": lines(300, "s1")}, base)
        second = self.commit({"s2.rs": lines(300, "s2")}, first)
        merge = self.commit({"s1.rs": lines(300, "s1"), "s2.rs": lines(300, "s2")}, feature, second,
                            message="merge\n\nTransform: git merge side\n")
        label = ("judge-required",)
        self.assertEqual(self.fails(merge, default=base, scope="pr", labels=label),
                         ["pull request: 610 changed lines"])
        self.assertEqual(self.fails(merge, base=base, default=base, labels=label), [])

    def test_a_transform_commit_that_reaches_the_head_through_a_merge_counts(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        feature = self.commit({"f.rs": lines(50, "f")}, base)
        side = self.commit({"t.rs": lines(500, "t")}, base, message="t\n\nTransform: gen\n")
        merge = self.commit({"t.rs": lines(500, "t")}, feature, side)
        tip = self.commit({"b.rs": lines(50, "b")}, merge)
        label = ("judge-required",)
        got = {labels: (self.fails(tip, default=base, scope="pr", labels=labels),
                        self.fails(tip, base=base, default=base, labels=labels)) for labels in (label, None)}
        counted = [f"{side[:10]}: 500 changed lines"]
        self.assertEqual(got, dict.fromkeys((label, None), (["pull request: 600 changed lines"], counted)))

    def test_a_merge_with_a_transform_parent_counts_by_its_combined_diff(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        transform = self.commit({"b.rs": lines(900)}, base, message="t\n\nTransform: rename\n")
        side = self.commit({"s.rs": lines(10, "s")}, base)
        merge = self.commit({"s.rs": lines(10, "s"), "r.rs": lines(450, "r")}, transform, side)
        self.assertEqual(self.fails(merge, base=base, default=base), [f"{merge[:10]}: 450 changed lines"])

    def test_a_labelled_pull_request_counts_the_commits_after_a_transform_as_one_diff(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        transform = self.commit({"gen.rs": lines(500, "g")}, base, message="t\n\nTransform: gen\n")
        added = self.commit({"x.rs": lines(300, "x")}, transform)
        tip = self.commit({"x.rs": lines(300, "y")}, added)
        got = [self.fails(tip, default=base, scope="pr", labels=labels, budget=299)
               for labels in (("judge-required",), (), None)]
        self.assertEqual(got, [["pull request: 300 changed lines"], ["pull request: 800 changed lines"],
                               ["pull request: 800 changed lines"]])

    def test_a_labelled_pull_request_still_leaves_out_the_lines_merged_in_from_its_base(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        own = self.commit({"own.rs": lines(150, "own")}, base, message="own")
        main = self.commit({"main.rs": lines(300, "main")}, base)
        merge = self.commit({"main.rs": lines(300, "main")}, own, main)
        transform = self.commit({"gen.rs": lines(500, "gen")}, merge, message="t\n\nTransform: gen\n")
        tip = self.commit({"late.rs": lines(260, "late")}, transform)
        got = [self.fails(tip, default=main, scope="pr", labels=labels) for labels in ((), ("judge-required",))]
        self.assertEqual(got, [["pull request: 910 changed lines"], ["pull request: 410 changed lines"]])

    def test_moved_lock_snapshot_and_board_changes_do_not_count(self) -> None:
        text = lines(300, "m")
        base = self.commit({"old.rs": text, "backlog.md": lines(1)})
        moved = self.commit({"old.rs": None, "new.rs": text}, base)
        locks = self.commit({"Cargo.lock": lines(500), "a/go.sum": lines(500, "g"),
                             "t/x.snap": lines(500, "s"), "t/x.snap.new": lines(500, "n")}, base)
        board = self.commit({"backlog.md": lines(900, "b"), "backlog/a.md": lines(900, "c")}, base)
        self.assertEqual([self.fails(rev, base=base) for rev in (moved, locks, board)], [[], [], []])

    def test_user_diff_and_attribute_configuration_does_not_change_a_count(self) -> None:
        root = self.commit({"a.rs": lines(450), "sub": ("160000", b"1")})
        bump = self.commit({"sub": ("160000", b"2")}, root)
        self.git("config", "diff.submodule", "log")
        self.git("config", "log.showRoot", "false")
        (self.root / ".git" / "info").mkdir(exist_ok=True)
        (self.root / ".git" / "info" / "attributes").write_text("* linguist-generated\n")
        self.assertEqual((self.fails(root), self.fails(bump, base=root)), ([f"{root[:10]}: 451 changed lines"], []))
        with budget._empty_repository(self.root) as bare:
            self.assertEqual(budget._lines(self.root, bare, root, bump), 2)

    def test_a_binary_attribute_and_a_typechange_keep_the_count_in_step(self) -> None:
        base = self.commit({"l": lines(1), "a.rs": lines(1)})
        hidden = self.commit({".gitattributes": b"* -diff\n", "h.rs": lines(450)}, base)
        typed = self.commit({"l": ("120000", b"target")}, base)
        self.assertEqual((self.fails(hidden, base=base), self.fails(typed, base=base)),
                         ([f"{hidden[:10]}: 451 changed lines"], []))

    def run_cli(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), *args],
                              capture_output=True, text=True, env=dict(os.environ, **(env or {})))

    def test_a_users_attribute_tree_does_not_mark_files_binary(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        marked = self.commit({".gitattributes": b"*.rs binary\n"}, base)
        tip = self.commit({"b.rs": lines(460)}, base)
        home = self.root / "home"
        home.mkdir()
        (home / ".gitconfig").write_text(f"[attr]\n\ttree = {self.git('rev-parse', marked + '^{tree}')}\n", encoding="utf-8")
        done = self.run_cli("--rev", tip, "--base", base, env={"HOME": str(home), "USERPROFILE": str(home)})
        self.assertEqual((done.returncode, done.stdout),
                         (1, f"review-budget: FAIL {tip[:10]}: 460 changed lines, over the 400-line review budget\n"), done.stderr)

    def test_the_environment_a_hook_passes_does_not_steer_the_count(self) -> None:
        default = self.commit({".gitattributes": b"g.rs linguist-generated\n"})
        tip = self.commit({"g.rs": lines(450), "h.rs": lines(5, "h")}, default)
        nowhere = str(self.root / "nowhere")
        done = self.run_cli("--rev", tip, "--base", default, "--default", default, env={
            "GIT_DIR": nowhere, "GIT_INDEX_FILE": nowhere, "GIT_CONFIG_PARAMETERS": "'core.attributesfile'='x'"})
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_the_command_reports_the_failure_and_the_default_branchs_own_budget(self) -> None:
        shipped = SCRIPT.read_text(encoding="utf-8").replace("REVIEW_BUDGET = 400", "REVIEW_BUDGET = 300")
        default = self.commit({"scripts/atlas-review-budget.py": shipped.encode()})
        tip = self.commit({"b.rs": lines(450)}, default)
        over, ok, bad = (self.run_cli("--rev", tip, "--base", default, "--default", default),
                         self.run_cli("--rev", default), self.run_cli("--rev", "nonexistent"))
        self.assertEqual((over.returncode, ok.returncode, bad.returncode), (1, 0, 2))
        self.assertIn(f"{tip[:10]}: 450 changed lines", over.stdout)
        self.assertIn("the default branch's is 300", over.stderr)

    def test_the_command_exempts_on_the_trailer_alone_without_labels_and_says_so(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        tip = self.commit({"b.rs": lines(900)}, base, message="t\n\nTransform: rename\n")
        hook, unlabelled, labelled = (self.run_cli("--rev", tip, "--base", base, *args)
                                      for args in ((), ("--labels", ""), ("--labels", "x,judge-required")))
        self.assertEqual((hook.returncode, unlabelled.returncode, labelled.returncode), (0, 1, 0))
        self.assertIn("exempt on the Transform trailer alone", hook.stderr)
        self.assertNotIn("trailer alone", unlabelled.stderr + labelled.stderr)


if __name__ == "__main__":
    unittest.main()
