"""Real Git and Cargo package controls; packages have no dependencies."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas_release_checkout as tool
import atlas_release_receipt as receipts


@unittest.skipUnless(shutil.which("git") and shutil.which("cargo"), "needs Git and Cargo")
class Checkout(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atlas-receipt-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.run_git("init", "-b", "main")
        self.run_git("remote", "add", "origin", "https://github.com/ryancinsight/fixture.git")
        (self.root / "Cargo.toml").write_text(
            '[workspace]\nmembers = ["crates/receipt-fixture", "crates/unrelated"]\nresolver = "3"\n')
        for name, version in (("receipt-fixture", "0.2.1"), ("unrelated", "0.1.0")):
            member = self.root / "crates" / name
            (member / "src").mkdir(parents=True)
            (member / "Cargo.toml").write_text(
                f'[package]\nname = "{name}"\nversion = "{version}"\nedition = "2024"\n')
            (member / "src/lib.rs").write_text("pub fn x() -> u32 { 1 }\n")
        self.package = self.root / "crates/receipt-fixture"
        subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=self.root, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.a = self.commit()
        toolchain = subprocess.check_output(["cargo", "--version"], cwd=self.root).decode().split()[1]
        identity = hashlib.sha256()
        for program in ("rustc", "cargo"):
            identity.update(subprocess.check_output([program, f"+{toolchain}", "--version", "--verbose"],
                            cwd=self.root).rstrip(b"\n") + b"\n")
        initial = receipts.Receipt("ryancinsight/fixture", "receipt-fixture", "0.2.1",
                                  self.a, "a" * 64, ".github/workflows/rust-release.yml", toolchain, identity.hexdigest(),
                                  1, 1, 2, 3, "b" * 64)
        self.archive, self.path = tool.package_checkout(self.root, initial, self.a)
        self.receipt = replace(initial, checksum=hashlib.sha256(self.archive).hexdigest())
        # This separate native Cargo test has synthetic registry and admission
        # evidence; the exact admission verifier has its own source fixtures.
        patcher = patch.object(tool, "reverify_admission", return_value=self.receipt)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], stderr=subprocess.DEVNULL).decode().strip()

    def commit(self):
        self.run_git("add", ".")
        self.run_git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                     "-c", "commit.gpgsign=false", "commit", "-m", "fixture")
        return self.run_git("rev-parse", "HEAD")

    def fetch(self, url):
        if url.startswith("https://index.crates.io/"):
            return 200, json.dumps({"name": self.receipt.name, "vers": self.receipt.version,
                                    "cksum": self.receipt.checksum, "yanked": False}).encode()
        if url.startswith("https://crates.io/api/"):
            return 200, b'{"users":[{"login":"ryancinsight"}]}'
        return 200, self.archive

    def test_real_git_a_to_b_unchanged_package(self):
        self.assertEqual(self.path, "crates/receipt-fixture")
        (self.root / "crates/unrelated/src/lib.rs").write_text("pub fn x() -> u32 { 2 }\n")
        current = self.commit()
        self.assertEqual(tool.verify_checkout(self.receipt, current, self.root, fetch=self.fetch),
                         self.receipt)

    def test_real_b_source_change_is_not_old_archive(self):
        (self.package / "src/lib.rs").write_text("pub fn x() -> u32 { 2 }\n")
        current = self.commit()
        with self.assertRaisesRegex(ValueError, "payload drift"):
            tool.verify_checkout(self.receipt, current, self.root, fetch=self.fetch)

    def test_ledger_must_be_committed_relative_file(self):
        (self.root / "ledger.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "unexpected ignored"):
            tool.committed_ledger(self.root, Path("ledger.json"), self.receipt.repository, self.a)
        current = self.commit()
        self.assertEqual(tool.committed_ledger(self.root, Path("ledger.json"),
                                              self.receipt.repository, current), b"{}")
        with self.assertRaisesRegex(ValueError, "repository-relative"):
            tool.committed_ledger(self.root, self.root / "ledger.json",
                                  self.receipt.repository, current)
        (self.root / "link.json").symlink_to("ledger.json")
        current = self.commit()
        with self.assertRaisesRegex(ValueError, "nonregular|regular committed"):
            tool.committed_ledger(self.root, Path("link.json"), self.receipt.repository, current)

    def test_assume_unchanged_cannot_hide_ledger_or_source(self):
        ledger = self.root / "ledger.json"
        ledger.write_text("{}")
        current = self.commit()
        self.run_git("update-index", "--assume-unchanged", "ledger.json")
        ledger.write_text('{"unreviewed":true}')
        self.assertEqual(self.run_git("status", "--porcelain"), "")
        with self.assertRaisesRegex(ValueError, "hidden"):
            tool.committed_ledger(self.root, Path("ledger.json"), self.receipt.repository, current)
        self.run_git("update-index", "--no-assume-unchanged", "ledger.json")
        ledger.write_text("{}")
        self.run_git("update-index", "--skip-worktree", "crates/receipt-fixture/src/lib.rs")
        (self.package / "src/lib.rs").write_text("pub fn x() -> u32 { 99 }\n")
        with self.assertRaisesRegex(ValueError, "hidden"):
            tool.package_checkout(self.root, self.receipt, current)

    def test_dirty_and_wrong_head_rejected_before_packaging(self):
        with self.assertRaisesRegex(ValueError, "revision differ"):
            tool.package_checkout(self.root, self.receipt, "d" * 40)
        with self.assertRaisesRegex(ValueError, "actual Rust/Cargo identity"):
            tool.package_checkout(self.root, replace(self.receipt, toolchain_identity="f" * 64), self.a)
        (self.root / "untracked").touch()
        with self.assertRaisesRegex(ValueError, "unexpected ignored"):
            tool.package_checkout(self.root, self.receipt, self.a)


if __name__ == "__main__":
    unittest.main()
