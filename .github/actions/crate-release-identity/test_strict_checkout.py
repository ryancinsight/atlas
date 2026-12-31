"""Actual Git fixtures only: no Cargo, network, or private checkout content."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from strict_checkout import bound_target, external_directory, external_target, strict_checkout, validate_portable_paths


class SourceIdentity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.outer = Path(self.temp.name).resolve()
        self.root = self.outer / "repo"
        self.root.mkdir()
        (self.root / ".cargo").mkdir()
        for name, content in {
            "Cargo.toml": b"[workspace]\n",
            "Cargo.lock": b"version = 4\n",
            ".cargo/config.toml": b"[net]\noffline = true\n",
            ".gitignore": b"target/\n.env\n.cargo/extra\n",
        }.items():
            (self.root / name).write_bytes(content)
        self.git("init", "-q")
        hooks = self.outer / "empty-hooks"
        hooks.mkdir()
        self.git("config", "--local", "core.hooksPath", str(hooks))
        self.git("config", "--local", "core.autocrlf", "false")
        self.git("add", ".")
        self.commit()
        self.revision = self.git("rev-parse", "HEAD").decode().strip()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args])

    def commit(self):
        self.git("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")

    def check(self):
        strict_checkout(self.root, self.revision, required=("Cargo.toml", "Cargo.lock"))

    def test_exact_checkout_and_external_target(self):
        self.check()
        target = self.outer / "output"
        target.mkdir()
        with patch.dict(os.environ, {"CARGO_TARGET_DIR": str(target)}):
            self.assertEqual(external_target(self.root, target), target)
            with self.assertRaisesRegex(ValueError, "external"):
                external_target(self.root, self.outer)
            (target / "stale").write_bytes(b"synthetic stale output")
            self.assertEqual(external_directory(self.root, target), target)
            self.assertEqual(bound_target(self.root, target), target)
            with patch.object(Path, "open", side_effect=AssertionError("opened stale target")):
                with self.assertRaisesRegex(ValueError, "empty"):
                    external_target(self.root, target)
        with patch.dict(os.environ, {"CARGO_TARGET_DIR": str(self.outer)}):
            with self.assertRaisesRegex(ValueError, "actual CARGO_TARGET_DIR"):
                external_target(self.root, target)

    def test_cargo_intermediates_must_bind_independent_empty_directory(self):
        target = self.outer / "target"
        build = self.outer / "build"
        target.mkdir()
        build.mkdir()
        setting = "CARGO_BUILD_BUILD_DIR"
        with patch.dict(os.environ, {"CARGO_TARGET_DIR": str(target), setting: str(build)}):
            self.assertEqual(external_target(self.root, target), target)
            self.assertEqual(external_target(self.root, build, setting=setting), build)
            with self.assertRaisesRegex(ValueError, setting):
                external_target(self.root, target, setting=setting)
            (build / "stale").mkdir()
            with self.assertRaisesRegex(ValueError, "empty"):
                external_target(self.root, build, setting=setting)
            self.assertEqual(bound_target(self.root, build, setting=setting), build)


    def test_hidden_workspace_manifest_and_config(self):
        for flag, filename in (("assume-unchanged", "Cargo.toml"),
                               ("skip-worktree", ".cargo/config.toml")):
            with self.subTest(flag=flag):
                self.git("update-index", "--" + flag, filename)
                file = self.root / filename
                old = file.read_bytes()
                file.write_bytes(b"bogus")
                self.assertEqual(self.git("status", "--porcelain"), b"")
                with self.assertRaisesRegex(ValueError, "hidden"):
                    self.check()
                file.write_bytes(old)
                self.git("update-index", "--no-" + flag, filename)

    def test_ignored_secret_never_opened_and_directory_not_traversed(self):
        ignored = self.root / ".env"
        ignored.write_bytes(b"synthetic sensitive input")
        with patch.object(Path, "open", side_effect=AssertionError("opened unverified path")):
            with self.assertRaisesRegex(ValueError, "unexpected ignored"):
                self.check()
        ignored.unlink()
        ignored_dir = self.root / "target"
        ignored_dir.mkdir()
        original_scan = os.scandir

        def observed_scan(path):
            self.assertNotEqual(path, ignored_dir)
            return original_scan(path)

        with patch("strict_checkout.os.scandir", side_effect=observed_scan):
            with self.assertRaisesRegex(ValueError, "unexpected ignored"):
                self.check()

    def test_untracked_and_dirty_and_staged(self):
        unknown = self.root / "build.rs"
        unknown.write_bytes(b"synthetic")
        with self.assertRaisesRegex(ValueError, "unexpected ignored"):
            self.check()
        unknown.unlink()
        (self.root / "Cargo.toml").write_bytes(b"bogus")
        with self.assertRaisesRegex(ValueError, "worktree bytes"):
            self.check()
        self.git("add", "Cargo.toml")
        with self.assertRaisesRegex(ValueError, "index differs"):
            self.check()

    def test_windows_listing_metadata_uses_real_identity(self):
        import strict_checkout as provider
        from types import SimpleNamespace
        file = self.root / "Cargo.toml"
        # Simulate documented Win32 DirEntry zero identity. The real no-follow
        # stat must be used, not the listing's inode/device/link-count fields.
        entry = SimpleNamespace(stat=lambda **_: SimpleNamespace(
            st_dev=0, st_ino=0, st_nlink=0, st_mode=0))
        actual = provider._entry_metadata(entry, file, windows=True)
        self.assertEqual(provider._snapshot_identity(actual),
                         provider._snapshot_identity(os.stat(file, follow_symlinks=False)))
        self.assertTrue(provider._ordinary(actual, directory=False))
        self.assertEqual(provider._entry_metadata(entry, file, windows=False).st_nlink, 0)


    def test_hardlink_rejected(self):
        file = self.root / "Cargo.toml"
        backup = self.outer / "different"
        os.link(file, backup)
        with self.assertRaisesRegex(ValueError, "nonregular or aliased"):
            self.check()

    def test_symlink_and_worktree_rejected(self):
        external = self.outer / "different"
        external.write_bytes((self.root / "Cargo.toml").read_bytes())
        (self.root / "Cargo.toml").unlink()
        alias = self.root / "Cargo.toml"
        alias.symlink_to(external)
        with self.assertRaisesRegex(ValueError, "nonregular or aliased"):
            self.check()
        alias.unlink()
        alias.write_bytes(external.read_bytes())
        worktree = self.outer / "linked"
        self.git("worktree", "add", "--detach", str(worktree), self.revision)
        with self.assertRaisesRegex(ValueError, "independent Git directory"):
            strict_checkout(worktree, self.revision)

    def _assert_same_inode_swap_rejected(self, *, directory):
        import strict_checkout as provider
        path = self.root / (".cargo" if directory else "Cargo.toml")
        outside = self.outer / "moved"
        before = path.stat()
        original = provider._layout
        mutated = False

        def swapped(root, files):
            nonlocal mutated
            self.assertFalse(mutated, "fixture must mutate only once")
            result = original(root, files)
            # A failed fixture setup is not evidence that the provider rejected
            # an alias. Assertions must escape the provider-error expectation.
            try:
                path.rename(outside)
                path.symlink_to(outside, target_is_directory=directory)
                self.assertTrue(path.is_symlink(), "fixture did not create an alias")
                self.assertTrue(os.path.samestat(before, outside.stat()))
                self.assertTrue(os.path.samestat(before, path.stat()))
            except OSError as error:
                self.fail(f"same-inode swap fixture setup failed: {error}")
            mutated = True
            return result

        with patch("strict_checkout._layout", side_effect=swapped) as layout:
            with self.assertRaises((ValueError, OSError)):
                self.check()
            self.assertTrue(mutated, "provider failed before fixture mutation")
            self.assertEqual(layout.call_count, 1)

    def test_same_inode_symlink_swap_after_layout_rejected(self):
        self._assert_same_inode_swap_rejected(directory=False)

    def test_same_inode_directory_reparse_swap_after_layout_rejected(self):
        self._assert_same_inode_swap_rejected(directory=True)

    def test_swap_fixture_setup_failure_is_not_provider_success(self):
        # Exercise the real test oracle with two independently injected setup
        # failures; both must surface as assertion failures, never guard passes.
        for directory in (False, True):
            for operation in ("rename", "symlink_to"):
                with self.subTest(directory=directory, operation=operation):
                    with patch.object(Path, operation, side_effect=OSError("fixture setup denied")):
                        with self.assertRaisesRegex(AssertionError, "swap fixture setup failed"):
                            self._assert_same_inode_swap_rejected(directory=directory)
                    if operation == "symlink_to":
                        path = self.root / (".cargo" if directory else "Cargo.toml")
                        self.assertFalse(path.exists())
                        (self.outer / "moved").rename(path)
                    self.check()

    def test_native_file_and_ancestor_handles(self):
        import strict_checkout as provider
        for relative, path in (("Cargo.toml", self.root / "Cargo.toml"),
                               (".cargo/config.toml", self.root / ".cargo")):
            with self.subTest(relative=relative):
                destination = self.outer / "moved"
                before = path.stat()
                expected = (self.root / relative).read_bytes()
                with provider._safe_file(self.root, relative) as source:
                    self.assertEqual(source.read(), expected)
                    if os.name == "nt":
                        # Hold both the checked leaf and its ancestor without
                        # delete sharing. No ACL or privilege changes are made.
                        with self.assertRaises(OSError):
                            path.rename(destination)
                        self.assertTrue(os.path.samestat(before, path.stat()))
                        self.assertFalse(destination.exists())
                # Positive control: identical rename/restore must succeed
                # after handles close, excluding an ACL or path restriction.
                path.rename(destination)
                self.assertFalse(path.exists())
                self.assertTrue(os.path.samestat(before, destination.stat()))
                destination.rename(path)
                self.assertTrue(os.path.samestat(before, path.stat()))
                self.assertFalse(destination.exists())
                self.assertEqual((self.root / relative).read_bytes(), expected)

    def test_native_file_alias_handle(self):
        import strict_checkout as provider
        # Actual alias object, not simulated DirEntry/attribute flags.
        file_alias = self.outer / "file-alias"
        file_alias.symlink_to(self.root / "Cargo.toml")
        try:
            if os.name == "nt":
                with self.assertRaisesRegex(ValueError, "reparse point"):
                    with provider._windows_handle(file_alias, False):
                        self.fail("accepted file reparse point")
            else:
                with self.assertRaises(OSError):
                    with provider._safe_file(self.outer, file_alias.name):
                        self.fail("followed file symlink")
        finally:
            file_alias.unlink()

    def test_native_directory_alias_handle(self):
        import strict_checkout as provider
        directory_alias = self.outer / "directory-alias"
        if os.name == "nt":
            # Junction creation needs no elevation or privilege changes.
            # If this runner cannot create/inspect a real junction, fail CI.
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J",
                            str(directory_alias), str(self.root / ".cargo")],
                           check=True, capture_output=True)
            try:
                with self.assertRaisesRegex(ValueError, "reparse point"):
                    with provider._windows_handle(directory_alias, True):
                        self.fail("accepted directory junction")
            finally:
                directory_alias.rmdir()
        else:
            directory_alias.symlink_to(self.root / ".cargo", target_is_directory=True)
            try:
                with self.assertRaises(OSError):
                    with provider._safe_directory(self.outer, (directory_alias.name,)):
                        self.fail("followed directory symlink")
            finally:
                directory_alias.unlink()

    def test_hidden_index_flag_set_during_verification_rejected(self):
        import strict_checkout as provider
        original = provider._verify_blob
        def hidden(root, relative, expected, info):
            original(root, relative, expected, info)
            self.git("update-index", "--assume-unchanged", "Cargo.toml")
        with patch("strict_checkout._verify_blob", side_effect=hidden):
            with self.assertRaisesRegex(ValueError, "hidden"):
                self.check()


    def test_ambient_git_path_override_rejected(self):
        with patch.dict(os.environ, {"GIT_INDEX_FILE": "/irrelevant"}):
            with self.assertRaisesRegex(ValueError, "independent Git directory"):
                self.check()

    def test_common_git_dir_and_alternates_rejected_before_git(self):
        # An actual Git fixture is redirected to a separate administrative
        # directory. A metadata-only guard must reject every pointer.
        for path in ("commondir", "objects/info/alternates", "objects/info/http-alternates"):
            with self.subTest(path=path):
                marker = self.root / ".git" / path
                marker.write_bytes(b"synthetic external administrative store")
                with patch("strict_checkout._git", side_effect=AssertionError("followed alternate Git store")):
                    with self.assertRaisesRegex(ValueError, "shared Git"):
                        self.check()
                marker.unlink()
        self.check()

    def test_dangling_git_redirection_rejected_without_git(self):
        for name in ("commondir", "objects/info/alternates", "objects/info/http-alternates"):
            with self.subTest(name=name):
                pointer = self.root / ".git" / name
                pointer.symlink_to(self.outer / "nonexistent")
                with patch("strict_checkout._git", side_effect=AssertionError("followed dangling redirect")):
                    with self.assertRaisesRegex(ValueError, "shared Git"):
                        self.check()
                pointer.unlink()


    def test_actual_external_common_directory_rejected(self):
        import shutil
        outside = self.outer / "external-git"
        shutil.copytree(self.root / ".git", outside)
        common = self.root / ".git" / "commondir"
        common.write_bytes((str(outside) + "\n").encode("utf-8"))
        self.assertEqual(Path(self.git("rev-parse", "--path-format=absolute",
                                       "--git-common-dir").decode().strip()), outside)
        self.assertEqual(self.git("rev-parse", "HEAD").decode().strip(), self.revision)
        with self.assertRaisesRegex(ValueError, "shared Git"):
            self.check()


    def test_reported_common_git_directory_must_match(self):
        import strict_checkout as provider
        original = provider._git
        def outside(root, *args):
            if "--git-common-dir" in args:
                return str(self.outer).encode()
            return original(root, *args)
        with patch("strict_checkout._git", side_effect=outside):
            with self.assertRaisesRegex(ValueError, "Git paths"):
                self.check()

    def test_git_config_override_rejected(self):
        with patch.dict(os.environ, {"GIT_CONFIG_COUNT": "1"}):
            with self.assertRaisesRegex(ValueError, "independent Git directory"):
                self.check()


    def test_portable_prefix_and_file_directory_collision(self):
        for paths in (["src/unit.rs", "SRC/other.rs"], ["src", "src/a.rs"],
                      ["src/a.rs", "src"], ["café/unit.rs", "cafe\u0301/other.rs"],
                      ["src/a.rs", "src/a.rs"], ["src/A.rs", "src/a.rs"],
                      ["src/a\u0345\u0301/file.rs", "src/a\u0301\u0345/other.rs"],
                      [".git/config"], [".g\u200cit/config"], ["git~1/config"],
                      ["COM¹.txt"], ["LPT²"], ["NUL.txt"], ["NUL .txt"],
                      ["src~1/unit.rs"], ["../source"]):
            with self.subTest(paths=paths), self.assertRaisesRegex(ValueError, "unsafe|colliding"):
                validate_portable_paths(paths)
        validate_portable_paths(["src/unit.rs", "src/other.rs", "Cargo.toml"])


if __name__ == "__main__":
    unittest.main()
