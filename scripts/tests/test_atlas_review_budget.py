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
        kwargs.setdefault("budget", 400)  # preserve legacy counting oracles independently of policy
        return budget.review_failures(root or self.root, rev, **kwargs)

    def test_explicit_four_hundred_line_counting_oracle(self) -> None:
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
                         (1, "review-budget: FAIL 'b.rs': 0 -> 460 physical source lines (new files <400; existing debt may not grow)\n"), done.stderr)

    def test_the_environment_a_hook_passes_does_not_steer_the_count(self) -> None:
        default = self.commit({".gitattributes": b"g.rs linguist-generated\n"})
        tip = self.commit({"g.rs": lines(450), "h.rs": lines(5, "h")}, default)
        nowhere = str(self.root / "nowhere")
        done = self.run_cli("--rev", tip, "--base", default, "--default", default, env={
            "GIT_DIR": nowhere, "GIT_INDEX_FILE": nowhere, "GIT_CONFIG_PARAMETERS": "'core.attributesfile'='x'"})
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_the_command_reports_the_failure_and_the_default_branchs_own_budget(self) -> None:
        shipped = SCRIPT.read_text(encoding="utf-8").replace("COMMIT_LIMIT = 2000", "COMMIT_LIMIT = 1900")
        default = self.commit({"scripts/atlas-review-budget.py": shipped.encode()})
        tip = self.commit({f"b{i}.rs": lines(350, str(i)) for i in range(6)}, default)
        over, ok, bad = (self.run_cli("--rev", tip, "--base", default, "--default", default),
                         self.run_cli("--rev", default), self.run_cli("--rev", "nonexistent"))
        self.assertEqual((over.returncode, ok.returncode, bad.returncode), (1, 0, 2))
        self.assertIn(f"{tip[:10]}: 2100 changed lines", over.stdout)
        self.assertIn("the default branch's is 1900", over.stderr)

    def test_the_command_exempts_on_the_trailer_alone_without_labels_and_says_so(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        tip = self.commit({f"b{i}.rs": lines(350, str(i)) for i in range(6)}, base, message="t\n\nTransform: rename\n")
        hook, unlabelled, labelled = (self.run_cli("--rev", tip, "--base", base, *args)
                                      for args in ((), ("--labels", ""), ("--labels", "x,judge-required")))
        self.assertEqual((hook.returncode, unlabelled.returncode, labelled.returncode), (0, 1, 0))
        self.assertIn("exempt on the Transform trailer alone", hook.stderr)
        self.assertNotIn("trailer alone", unlabelled.stderr + labelled.stderr)


    def test_strict_new_commit_and_source_boundaries(self) -> None:
        base = self.commit({"old.rs": lines(460)})
        payload = {f"f{i}.rs": lines(399, str(i)) for i in range(5)}
        at = self.commit({**payload, "extra.rs": lines(4)}, base)
        over = self.commit({**payload, "extra.rs": lines(5)}, base)
        for rev, status in ((at, 0), (over, 1)):
            done = self.run_cli("--rev", rev, "--default", base)
            self.assertEqual(done.returncode, status, done.stdout + done.stderr)
        self.assertIn("2000 changed lines", self.run_cli("--rev", over, "--default", base).stdout)
        for n in (399, 400):
            rev = self.commit({"source.py": lines(n).rstrip(b"\n").replace(b"\n", b"\r\n")}, base)
            done = self.run_cli("--rev", rev, "--default", base)
            self.assertEqual(done.returncode, int(n == 400), done.stdout + done.stderr)

    def test_existing_file_debt_is_path_specific_nonincreasing(self) -> None:
        base = self.commit({"old.rs": lines(500), "unrelated.py": lines(600)})
        for count, status in ((499, 0), (500, 0), (501, 1)):
            rev = self.commit({"old.rs": lines(count, "new")}, base)
            done = self.run_cli("--rev", rev, "--default", base)
            self.assertEqual(done.returncode, status, done.stdout + done.stderr)
        moved = self.commit({"old.rs": None, "new.rs": lines(500)}, base)
        self.assertIn("0 -> 500", self.run_cli("--rev", moved, "--default", base).stdout)

    def test_transform_and_generated_marker_cannot_waive_source_ratchet(self) -> None:
        base = self.commit({"a.rs": lines(1), ".gitattributes": b"gen.rs linguist-generated\n"})
        marked = self.commit({".gitattributes": b"* linguist-generated\n", "b.rs": lines(400),
                              "gen.rs": lines(700)}, base, message="t\n\nTransform: gen")
        for scope in ("commits", "pr"):
            done = self.run_cli("--scope", scope, "--rev", marked, "--default", base,
                                "--labels", "judge-required")
            self.assertEqual(done.returncode, 1)
            self.assertIn("b.rs", done.stdout)
            self.assertNotIn("gen.rs", done.stdout)

    def test_large_pr_is_advisory_not_a_commit_or_file_exemption(self) -> None:
        base = self.commit({"a.rs": lines(5)})
        tip = base
        for j in range(6):
            tip = self.commit({f"f{j}_{i}.rs": lines(350, f"{j}/{i}") for i in range(5)}, tip)
        commits = self.run_cli("--rev", tip, "--default", base)
        self.assertEqual(commits.returncode, 0, commits.stdout + commits.stderr)
        pr = self.run_cli("--rev", tip, "--default", base, "--scope", "pr")
        self.assertEqual(pr.returncode, 0, pr.stdout + pr.stderr)
        self.assertIn("ADVISORY pull request: 10500 changed lines", pr.stdout)
        bad = self.commit({"new.rs": lines(400)}, tip)
        self.assertEqual(self.run_cli("--rev", bad, "--default", base, "--scope", "pr").returncode, 1)

    def test_two_small_commits_cannot_leave_an_oversized_source(self) -> None:
        base = self.commit({"a.rs": lines(1)})
        first = self.commit({"new.rs": lines(200)}, base)
        tip = self.commit({"new.rs": lines(400)}, first)
        for scope in ("commits", "pr"):
            done = self.run_cli("--rev", tip, "--default", base, "--scope", scope)
            self.assertEqual(done.returncode, 1)
            self.assertIn("0 -> 400 physical source lines", done.stdout)

    def test_native_shader_stub_and_extensionless_source_classification(self) -> None:
        base = self.commit({"old.rs": lines(500)})
        for path in ("bindings.pyi", "kernel.m", "shader.vert", "shader.frag", "kernel.comp",
                     "scripts/git-hooks/pre-push", ".githooks/check", "Makefile", "CMakeLists.txt",
                     "cmake/toolchain.cmake", "Dockerfile.test", "build.ninja"):
            with self.subTest(path=path):
                rev = self.commit({path: lines(400)}, base)
                self.assertIn("0 -> 400", self.run_cli("--rev", rev, "--default", base).stdout)
        for mode, name in (("100644", "scripts/build"), ("100755", "scripts/build.custom"),
                           ("100644", "scripts/worker.custom")):
            rev = self.commit({name: (mode, b"#!/bin/bash\n" + lines(399))}, base)
            self.assertIn("0 -> 400", self.run_cli("--rev", rev, "--default", base).stdout)
        regular_docs = self.commit({"LICENSE": lines(450)}, base)
        binary = self.commit({"program": ("100755", b"ELF\0" + b"\n" * 500)}, base)
        self.assertEqual(budget.file_size_failures(self.root, regular_docs, default=base), [])
        self.assertEqual(budget.file_size_failures(self.root, binary, default=base), [])

    def test_unknown_blob_prefix_is_bounded_and_reader_timeout_fails_closed(self) -> None:
        child = mock.Mock()
        child.stdout.read.return_value = b"#!"
        child.poll.return_value = None
        child.wait.return_value = 0
        with mock.patch.object(budget.subprocess, "Popen", return_value=child):
            self.assertTrue(budget._has_shebang(self.root, b"a" * 40))
        child.stdout.read.assert_called_once_with(2)
        child.terminate.assert_called_once()
        child.reset_mock()
        child.stdout.read.side_effect = [b"#", b"!"]
        with mock.patch.object(budget.subprocess, "Popen", return_value=child):
            self.assertTrue(budget._has_shebang(self.root, b"b" * 40))
        self.assertEqual(child.stdout.read.call_args_list, [mock.call(2), mock.call(1)])
        child.reset_mock()
        stalled = mock.Mock()
        stalled.is_alive.return_value = False
        with mock.patch.object(budget.subprocess, "Popen", return_value=child), \
                mock.patch.object(budget.threading, "Thread", return_value=stalled):
            with self.assertRaisesRegex(RuntimeError, "cannot inspect committed source prefix"):
                budget._has_shebang(self.root, b"a" * 40)
        stalled.join.assert_any_call(30)
        child.terminate.assert_called_once()
    def test_prefix_git_failure_after_two_bytes_or_before_retirement_is_not_success(self) -> None:
        for statuses in ([1, 1], [None, 1]):
            with self.subTest(statuses=statuses):
                child = mock.Mock()
                child.stdout.read.return_value = b"xx"
                child.poll.side_effect = statuses
                with mock.patch.object(budget.subprocess, "Popen", return_value=child):
                    with self.assertRaisesRegex(RuntimeError, "cannot inspect committed source prefix"):
                        budget._has_shebang(self.root, b"a" * 40)
                child.terminate.assert_not_called()
        child = mock.Mock()
        child.stdout.read.return_value = b""
        child.wait.return_value = 1
        child.poll.return_value = 1
        with mock.patch.object(budget.subprocess, "Popen", return_value=child):
            with self.assertRaisesRegex(RuntimeError, "cannot inspect committed source prefix"):
                budget._has_shebang(self.root, b"a" * 40)
        # Intentional retirement is not a natural Git failure.
        child.stdout.read.return_value = b"xx"
        child.poll.return_value = None
        child.wait.return_value = -15
        with mock.patch.object(budget.subprocess, "Popen", return_value=child):
            self.assertFalse(budget._has_shebang(self.root, b"a" * 40))

    def test_old_default_checker_limit_is_reported_as_inclusive(self) -> None:
        parent = self.commit({"scripts/atlas-review-budget.py": b"REVIEW_BUDGET = 400\n"})
        tip = self.commit({"a.rs": lines(3)}, parent)
        got = self.run_cli("--rev", tip, "--default", parent)
        self.assertEqual(got.returncode, 0)
        self.assertIn("default branch's is 401", got.stderr)


if __name__ == "__main__":
    unittest.main()
