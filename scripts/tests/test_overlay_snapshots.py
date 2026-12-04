"""Exercise the overlay CLI with real gitlinks and shallow file:// submodules."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
PROVIDER = "https://github.com/ryancinsight/provider"


class OverlaySnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="atlas-overlay-refs-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.stack = self.base / "atlas"
        self.stack.mkdir()
        self.env = {
            **os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "ATLAS_STACK_ROOT": str(self.stack), "PYTHONPATH": str(SCRIPTS),
        }
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
            self.env.pop(key, None)
        self.git(self.stack, "init", "-b", "main")
        for name in ("provider", "consumer"):
            repo = self.base / name
            repo.mkdir()
            self.git(repo, "init", "-b", "main")
            crate = repo / "old" if name == "provider" else repo
            crate.mkdir(exist_ok=True)
            manifest = f'[package]\nname = "{name}"\nversion = "1.0.0"\n'
            if name == "consumer":
                manifest += f'[dependencies]\nprovider = {{ git = "{PROVIDER}", version = "^1" }}\n'
                self.lock(repo, "1.0.0")
            (crate / "Cargo.toml").write_text(manifest, encoding="utf-8")
            self.commit(repo, "Initial package")
            self.git(self.stack, "submodule", "add", "--depth=1", repo.as_uri(), "repos/" + name)
        (self.stack / ".cargo").mkdir()
        self.config = self.stack / ".cargo/config.toml"
        self.config.write_text("[net]\nretry = 2\n", encoding="utf-8")
        self.script = self.stack / "scripts/atlas-stack-overlay.py"
        self.script.parent.mkdir()
        shutil.copyfile(SCRIPTS / self.script.name, self.script)
        self.commit(self.stack, "Record gitlinks")
        self.cli("generate", "--pinned")
        self.commit(self.stack, "Record overlay")

    def git(self, repo, *args):
        return subprocess.run(["git", "-c", "protocol.file.allow=always", *args], cwd=repo,
                              env=self.env, check=True, capture_output=True, text=True,
                              timeout=30).stdout.strip()

    def commit(self, repo, message):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-m", message)

    def lock(self, repo, version):
        (repo / "Cargo.lock").write_text(
            f'version = 3\n[[package]]\nname = "provider"\nversion = "{version}"\n'
            f'source = "git+{PROVIDER}#{"1" * 40}"\n', encoding="utf-8")

    def cli(self, *args, status=0):
        result = subprocess.run([sys.executable, str(self.script), *args], cwd=self.stack,
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        if args[0] == "check" and status == 0:
            self.assertIn("stack aligned:", result.stdout)
        return result.stdout + result.stderr

    def test_relocation_and_controlled_pointer_advance(self):
        original = self.config.read_bytes()
        self.assertIn(b'repos/provider/old"', original)
        remote = self.base / "provider"
        self.git(remote, "mv", "old", "new")
        self.commit(remote, "Relocate package at the same version")
        self.git(self.stack, "submodule", "update", "--depth=1", "--remote")
        self.cli("check", "--pinned")
        self.cli("check", "--tips")
        self.assertEqual(self.config.read_bytes(), original)
        self.cli("generate", "--pinned")
        self.assertEqual(self.config.read_bytes(), original)
        self.cli("generate", "--tips")
        preview = self.config.read_bytes()
        self.assertEqual(preview, original.replace(b'repos/provider/old"', b'repos/provider/new"'))
        self.git(self.stack, "restore", ".cargo/config.toml")
        self.git(self.stack, "add", "repos/provider")
        self.cli("check", "--pinned")  # A staged pointer has not entered Atlas HEAD.
        self.git(self.stack, "commit", "-m", "Advance only the provider")
        stale = self.cli("check", "--pinned", status=1)
        self.assertIn("dangling overlay path `repos/provider/old`", stale)
        self.assertIn("differs from a fresh generation", stale)
        self.cli("check", "--tips")
        self.cli("generate", "--pinned")
        self.assertEqual(self.config.read_bytes(), preview)
        self.cli("check", "--pinned")
        self.cli("generate", "--pinned")
        self.assertEqual(self.config.read_bytes(), preview)

    def test_bad_tip_lock_and_clean_checkout(self):
        remote = self.base / "consumer"
        self.lock(remote, "0.9.0")
        self.commit(remote, "Stale provider lock")
        self.git(self.stack / "repos/consumer", "fetch", "--depth=1", "origin")
        self.cli("check", "--pinned")
        output = self.cli("check", "--tips", status=1)
        self.assertIn("PIN DRIFT: repos/consumer/Cargo.lock", output)
        self.assertIn("locked 0.9.0, local tree 1.0.0", output)
        self.assertNotIn("OVERLAY:", output)

    def test_dirty_lock_is_only_a_worktree_failure(self):
        self.lock(self.stack / "repos/consumer", "0.8.0")
        self.cli("check", "--pinned")
        self.cli("check", "--tips")
        self.assertIn("locked 0.8.0", self.cli("check", status=1))

    def test_incompatible_provider_tip(self):
        remote = self.base / "provider"
        path = remote / "old/Cargo.toml"
        path.write_text(path.read_text(encoding="utf-8").replace("1.0.0", "2.0.0"), encoding="utf-8")
        self.commit(remote, "Breaking provider version")
        self.git(self.stack / "repos/provider", "fetch", "--depth=1", "origin")
        self.cli("check", "--pinned")
        output = self.cli("check", "--tips", status=1)
        self.assertIn("REQUIREMENT LAG:", output)
        self.assertIn("locked 1.0.0, local tree 2.0.0", output)
        self.assertNotIn("OVERLAY:", output)

    def test_unavailable_gitlink_is_independent_of_tip_compatibility(self):
        oid = "1" * 40
        self.git(self.stack, "update-index", "--cacheinfo", f"160000,{oid},repos/provider")
        self.git(self.stack, "commit", "-m", "Record an unavailable gitlink")
        self.cli("check", "--tips")
        output = self.cli("check", "--pinned", status=1)
        self.assertIn("provider", output)
        self.assertIn(oid, output)

    def test_source_flags_are_exclusive(self):
        output = self.cli("check", "--pinned", "--tips", status=2)
        self.assertIn("not allowed with", output)

    def test_missing_default_ref_cannot_fall_back_to_main(self):
        member = self.stack / "repos/provider"
        self.git(member, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        self.git(member, "rev-parse", "--verify", "origin/main")
        self.cli("check", "--pinned")
        self.assertIn("provider", self.cli("check", "--tips", status=1))

    def test_bad_requirement_alone_fails_even_with_a_matching_tip_lock(self):
        remote = self.base / "consumer"
        path = remote / "Cargo.toml"
        path.write_text(path.read_text(encoding="utf-8").replace("^1", "^2"), encoding="utf-8")
        self.commit(remote, "Advance the consumer ahead of the provider")
        self.git(self.stack / "repos/consumer", "fetch", "--depth=1", "origin")
        self.cli("check", "--pinned")
        output = self.cli("check", "--tips", status=1)
        self.assertIn("REQUIREMENT LAG:", output)
        self.assertNotIn("PIN DRIFT:", output)
        self.assertNotIn("OVERLAY:", output)

    def test_pinned_requirement_lag_fails_with_a_fresh_overlay(self):
        remote = self.base / "consumer"
        path = remote / "Cargo.toml"
        path.write_text(path.read_text(encoding="utf-8").replace("^1", "^2"), encoding="utf-8")
        self.commit(remote, "Require a provider the stack does not carry")
        self.git(self.stack, "submodule", "update", "--depth=1", "--remote", "repos/consumer")
        self.git(self.stack, "add", "repos/consumer")
        self.git(self.stack, "commit", "-m", "Record the lagging consumer")
        self.cli("generate", "--pinned")
        self.commit(self.stack, "Regenerate the overlay")
        output = self.cli("check", "--pinned", status=1)
        self.assertIn("REQUIREMENT LAG:", output)
        self.assertNotIn("OVERLAY:", output)

    def test_member_git_dir_uses_posix_separators(self):
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.remove, str(SCRIPTS))
        import importlib.util
        spec = importlib.util.spec_from_file_location("atlas_stack_overlay", self.script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        command = module._member_git("consumer")
        self.assertEqual(command[:2], ["git", "--git-dir"])
        self.assertNotIn("\\", command[2])
        self.assertTrue(command[2].endswith("repos/consumer/.git"), command[2])

    @unittest.skipUnless(sys.platform.startswith("linux"), "the workflow uses an Ubuntu runner")
    def test_hosted_commands_acquire_independent_shallow_snapshots(self):
        import yaml

        workflow = SCRIPTS.parent / ".github/workflows/atlas-stack-overlay.yml"
        jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
        self.assertIn("snapshot", jobs, "workflow must exercise both snapshot sources")
        snapshot = jobs["snapshot"]
        self.assertIs(snapshot["strategy"]["fail-fast"], False)
        self.assertCountEqual(snapshot["strategy"]["matrix"]["source"], ["pinned", "tips"])
        gate = jobs["overlay-check"]
        self.assertEqual(gate["needs"], "snapshot")
        self.assertEqual(gate["if"], "always()")
        verdict = gate["steps"][0]
        self.assertEqual(verdict["env"]["RESULT"], "${{ needs.snapshot.result }}")
        for outcome in ("success", "failure", "cancelled", "skipped"):
            result = subprocess.run(["bash", "-ec", verdict["run"]], env={**self.env, "RESULT": outcome})
            self.assertEqual(result.returncode == 0, outcome == "success")

        remote = self.base / "provider"
        self.git(remote, "mv", "old", "new")
        self.commit(remote, "Compatible default head moves after the pin")
        step, = [step for step in snapshot["steps"] if "run" in step]
        self.assertEqual(step["env"]["SOURCE"], "${{ matrix.source }}")
        for source in ("pinned", "tips"):
            clone = self.base / source
            self.git(self.base, "clone", "--depth=1", self.stack.as_uri(), str(clone))
            env = {**self.env, "ATLAS_STACK_ROOT": str(clone), "SOURCE": source, "GIT_ALLOW_PROTOCOL": "file"}
            result = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=clone,
                                    env=env, capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            member = clone / "repos/provider"
            self.assertEqual(self.git(member, "rev-parse", "--is-shallow-repository"), "true")
            expected = self.git(remote, "rev-parse", "HEAD" if source == "tips" else "HEAD^")
            self.assertEqual(self.git(member, "rev-parse", "HEAD"), expected)
            self.assertEqual((clone / ".cargo/config.toml").read_bytes(), self.config.read_bytes())

    def test_bad_recorded_lock_remains_a_failure_after_tip_repairs_it(self):
        remote = self.base / "consumer"
        self.lock(remote, "0.9.0")
        self.commit(remote, "Commit stale lock")
        self.git(self.stack, "submodule", "update", "--depth=1", "--remote", "repos/consumer")
        self.git(self.stack, "add", "repos/consumer")
        self.git(self.stack, "commit", "-m", "Record stale consumer")
        self.lock(remote, "1.0.0")
        self.commit(remote, "Repair the lock")
        self.git(self.stack, "submodule", "update", "--depth=1", "--remote", "repos/consumer")
        self.cli("check", "--tips")
        output = self.cli("check", "--pinned", status=1)
        self.assertIn("locked 0.9.0, local tree 1.0.0", output)
        self.assertNotIn("OVERLAY:", output)

    def test_unparseable_tip_lock_is_not_an_absent_lock(self):
        remote = self.base / "consumer"
        (remote / "Cargo.lock").write_text("[[broken", encoding="utf-8")
        self.commit(remote, "Commit unreadable lock")
        self.git(self.stack / "repos/consumer", "fetch", "--depth=1", "origin")
        self.cli("check", "--pinned")  # The provider intentionally has no root lock.
        self.assertIn("repos/consumer/Cargo.lock", self.cli("check", "--tips", status=1))

    def test_uninitialized_member_cannot_read_the_parent_repository(self):
        # A submodule without a gitfile is an empty directory inside Atlas.
        self.git(self.stack, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.git(self.stack, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.git(self.stack, "submodule", "deinit", "-f", "repos/provider")
        self.assertIn("git ls-tree failed for member 'provider'", self.cli("check", "--pinned", status=1))
        self.assertIn("cannot resolve fetched default for 'provider'", self.cli("check", "--tips", status=1))
