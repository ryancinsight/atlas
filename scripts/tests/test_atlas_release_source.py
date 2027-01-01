"""Real Git source and synthetic package controls; Cargo is never executed."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas_release_checkout as checkout
import atlas_release_receipt as receipt
from scripts.tests.test_atlas_release_archive import crate, NAME, VERSION, REPO, PACKAGE_PATH

MANIFEST = f'[package]\nname = "{NAME}"\nversion = "{VERSION}"\nreadme.workspace = true\n'.encode()
BUILD = b"fn main() {}"
SOURCE = b"pub fn fixture() {}"
README = b"Committed inherited readme"


class HistoricalSource(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="receipt-history-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "repo"
        self.root.mkdir()
        self.package = self.root / PACKAGE_PATH
        (self.package / "src").mkdir(parents=True)
        for path, value in {
            "Cargo.toml": f'[workspace]\nmembers = ["{PACKAGE_PATH}"]\n[workspace.package]\nreadme = "README.md"\n'.encode(),
            "Cargo.lock": b"version = 4\n",
            "README.md": README,
            ".gitignore": b".env\n",
            f"{PACKAGE_PATH}/Cargo.toml": MANIFEST,
            f"{PACKAGE_PATH}/src/lib.rs": SOURCE,
            f"{PACKAGE_PATH}/build.rs": BUILD,
        }.items():
            (self.root / path).write_bytes(value)
        self.git("init", "-q")
        self.git("remote", "add", "origin", "https://github.com/ryancinsight/fixture.git")
        self.a = self.commit()
        self.old = self.package_bytes(self.a)
        compiler = b"rustc 1.95.0 (fixture)\n"
        cargo = b"cargo 1.95.0 (fixture)\n"
        self.versions = {"rustc": compiler, "cargo": cargo}
        self.receipt = receipt.Receipt(REPO, NAME, VERSION, self.a, hashlib.sha256(self.old).hexdigest(),
                                       ".github/workflows/rust-release.yml", "1.95.0",
                                       hashlib.sha256(compiler + cargo).hexdigest(), 1, 1, 2, 3, "a" * 64)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args]).decode().strip()

    def commit(self):
        self.git("add", ".")
        self.git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def package_bytes(self, revision, **changes):
        files = {"Cargo.toml.orig": MANIFEST, "src/lib.rs": SOURCE,
                 "build.rs": BUILD, "README.md": README, **changes}
        return crate(revision, changes=files)

    def fetch(self, url):
        if url.startswith("https://index.crates.io/"):
            return 200, json.dumps({"name": NAME, "vers": VERSION, "yanked": False,
                                    "cksum": self.receipt.checksum}).encode()
        if url.startswith("https://crates.io/api/"):
            return 200, b'{"users":[{"login":"ryancinsight"}]}'
        return 200, self.old

    def verify(self, current, data):
        def ancestry(a, b):
            return subprocess.run(["git", "-C", str(self.root), "merge-base", "--is-ancestor", a, b],
                                  capture_output=True).returncode == 0
        return receipt.verify_reuse(self.receipt, current, data, PACKAGE_PATH, ancestry,
            lambda rev, path, payload: checkout.verify_package_sources(self.root, rev, path, payload),
            self.fetch)

    def test_exact_history_and_inherited_readme_a_to_b(self):
        (self.root / "unrelated.txt").write_bytes(b"unrelated")
        b = self.commit()
        self.assertEqual(self.verify(b, self.package_bytes(b)), self.receipt)

    def test_same_forged_old_and_new_archive_cannot_pass_historical_source(self):
        (self.package / "src/lib.rs").write_bytes(b"new")
        b = self.commit()
        self.old = self.package_bytes(self.a, **{"src/lib.rs": b"new"})
        self.receipt = replace(self.receipt, checksum=hashlib.sha256(self.old).hexdigest())
        with self.assertRaisesRegex(ValueError, "committed package source"):
            self.verify(b, self.package_bytes(b, **{"src/lib.rs": b"new"}))

    def test_changed_real_package_requires_bump_even_with_verified_sources(self):
        (self.package / "src/lib.rs").write_bytes(b"new")
        b = self.commit()
        with self.assertRaisesRegex(ValueError, "payload drift"):
            self.verify(b, self.package_bytes(b, **{"src/lib.rs": b"new"}))

    def test_forged_original_and_inherited_readme_rejected(self):
        for name in ("Cargo.toml.orig", "README.md"):
            previous = self.old
            old_receipt = self.receipt
            self.old = self.package_bytes(self.a, **{name: b"forged"})
            self.receipt = replace(self.receipt, checksum=hashlib.sha256(self.old).hexdigest())
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "committed"):
                self.verify(self.a, self.old)
            self.old, self.receipt = previous, old_receipt

    def test_hidden_ignored_input_and_git_history_override_rejected(self):
        checkout.ensure_checkout(self.root, REPO, self.a)
        ignored = self.root / ".env"
        ignored.write_bytes(b"synthetic ignored secret")
        with patch.object(Path, "open", side_effect=AssertionError("opened ignored input")):
            with self.assertRaisesRegex(ValueError, "unexpected ignored"):
                checkout.ensure_checkout(self.root, REPO, self.a)
        ignored.unlink()
        graft = self.root / ".git/info/grafts"
        graft.write_bytes(b"synthetic redirect")
        with self.assertRaisesRegex(ValueError, "redirected Git history"):
            checkout.ensure_checkout(self.root, REPO, self.a)

    def test_unverified_ledger_cannot_reach_package_or_registry(self):
        with patch.object(checkout, "reverify_admission", side_effect=ValueError("unverified admission")), \
                patch.object(checkout, "package_checkout") as package:
            with self.assertRaisesRegex(ValueError, "unverified admission"):
                checkout.verify_checkout(self.receipt, self.a, self.root)
            package.assert_not_called()


    def test_fresh_actual_workspace_output_bindings_without_cargo_execution(self):
        calls = []
        def fake(args, root, env, **_):
            calls.append(args[0:3])
            if args[0] in self.versions and args[2] == "--version":
                return self.versions[args[0]]
            target = Path(env["CARGO_TARGET_DIR"])
            build = Path(env["CARGO_BUILD_BUILD_DIR"])
            self.assertEqual(root, self.root)
            self.assertNotEqual(target, build)
            self.assertFalse(target.is_relative_to(root))
            self.assertFalse(build.is_relative_to(root))
            if args[2] == "metadata":
                self.assertFalse(list(target.iterdir()))
                self.assertFalse(list(build.iterdir()))
                return json.dumps({"workspace_root": str(root), "target_directory": str(target),
                                   "build_directory": str(build), "workspace_members": ["member"],
                                   "packages": [{"name": NAME, "version": VERSION, "id": "member",
                                                 "source": None, "publish": None,
                                                 "manifest_path": str(self.package / "Cargo.toml")}]}).encode()
            self.assertEqual(args[2], "package")
            self.assertIn("--locked", args)
            self.assertIn("--no-verify", args)
            self.assertEqual(Path(args[args.index("--target-dir") + 1]), target)
            (target / "package").mkdir()
            (target / "package" / f"{NAME}-{VERSION}.crate").write_bytes(self.old)
            return b""
        with patch.object(checkout, "cargo_output", side_effect=fake):
            data, path = checkout.package_checkout(self.root, self.receipt, self.a)
        self.assertEqual((data, path), (self.old, PACKAGE_PATH))
        self.assertEqual([c[2] for c in calls], ["--version", "--version", "metadata", "package"])


if __name__ == "__main__":
    unittest.main()
