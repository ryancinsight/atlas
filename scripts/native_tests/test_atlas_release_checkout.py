"""Real Git and Cargo package controls; packages have no dependencies."""
from dataclasses import replace
import hashlib
import json
import os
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
from atlas_git_process import clean_process_env


@unittest.skipUnless(shutil.which("git") and shutil.which("cargo"), "needs Git and Cargo")
class Checkout(unittest.TestCase):
    def prepare_repository(self):
        """Build the real private Git workspace before any Cargo invocation."""
        self.temp = tempfile.TemporaryDirectory(prefix="atlas-receipt-fixture-")
        self.addCleanup(self.temp.cleanup)
        private = Path(self.temp.name).resolve()
        self.root = private / "checkout"
        self.root.mkdir()
        # Cargo must never consult outside registry caches/config or fetch.
        global_config = private / "gitconfig"
        global_config.touch()
        hooks = private / "empty-hooks"
        hooks.mkdir()
        # The production strict-checkout contract rejects all Git config
        # overrides. Isolate configuration only in our fixture Git commands;
        # never carry these administrative overrides into qualification.
        self.git_config = {"GIT_CONFIG_GLOBAL": str(global_config), "GIT_CONFIG_NOSYSTEM": "1"}
        environment = {key: value for key, value in clean_process_env().items()
                       if not key.startswith("GIT_")}
        environment.update({
            "CARGO_HOME": str(private / "cargo-home"), "CARGO_NET_OFFLINE": "true",
        })
        fixture_env = patch.dict(os.environ, environment, clear=True)
        fixture_env.start()
        self.addCleanup(fixture_env.stop)
        self.run_git("init", "-b", "main", f"--template={hooks}")
        self.run_git("config", "core.hooksPath", str(hooks))
        self.run_git("config", "gc.auto", "0")
        self.run_git("config", "core.autocrlf", "false")
        self.run_git("config", "core.safecrlf", "false")
        self.run_git("remote", "add", "origin", "https://github.com/ryancinsight/fixture.git")
        (self.root / "Cargo.toml").write_text(
            '[workspace]\nmembers = ["crates/receipt-fixture", "crates/unrelated"]\nresolver = "3"\n[workspace.package]\nreadme = "README.md"\n', newline="\n")
        (self.root / "README.md").write_text("# Real workspace source\n", newline="\n")
        for name, version in (("receipt-fixture", "0.2.1"), ("unrelated", "0.1.0")):
            member = self.root / "crates" / name
            (member / "src").mkdir(parents=True)
            (member / "Cargo.toml").write_text(
                f'[package]\nname = "{name}"\nversion = "{version}"\nedition = "2024"\nreadme.workspace = true\n',
                newline="\n")
            (member / "src/lib.rs").write_text("pub fn x() -> u32 { 1 }\n", newline="\n")
        self.package = self.root / "crates/receipt-fixture"

    def setUp(self):
        self.prepare_repository()
        subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=self.root, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.a = self.commit()
        toolchain = subprocess.check_output(["cargo", "--version"], cwd=self.root).decode().split()[1]
        identity = hashlib.sha256()
        for program in ("rustc", "cargo"):
            identity.update(subprocess.check_output([program, f"+{toolchain}", "--version", "--verbose"],
                            cwd=self.root).rstrip(b"\r\n").replace(b"\r\n", b"\n") + b"\n")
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
        return subprocess.check_output(["git", "-C", str(self.root), *args],
                                       env={**os.environ, **self.git_config},
                                       stderr=subprocess.DEVNULL).decode().strip()

    def commit(self, *, staged=False):
        if not staged:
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
        (self.root / "crates/unrelated/src/lib.rs").write_text("pub fn x() -> u32 { 2 }\n", newline="\n")
        current = self.commit()
        self.assertEqual(tool.verify_checkout(self.receipt, current, self.root, fetch=self.fetch),
                         self.receipt)

    def test_real_b_source_change_is_not_old_archive(self):
        (self.package / "src/lib.rs").write_text("pub fn x() -> u32 { 2 }\n", newline="\n")
        current = self.commit()
        with self.assertRaisesRegex(ValueError, "payload drift"):
            tool.verify_checkout(self.receipt, current, self.root, fetch=self.fetch)

    def test_real_inherited_readme_and_normalized_manifest_are_bound(self):
        payload = receipts.archive_payload(self.archive, self.receipt.name,
                                          self.receipt.version, self.a, self.path)
        self.assertEqual(payload["README.md"].sha256,
                         hashlib.sha256(b"# Real workspace source\n").hexdigest())
        self.assertNotEqual(payload["Cargo.toml"], payload["Cargo.toml.orig"])
        (self.root / "README.md").write_text("# Changed workspace source\n", newline="\n")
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
        # Inject a real Git symlink tree entry without needing Windows
        # symlink creation privileges. The strict source policy rejects it.
        (self.root / "link.json").write_bytes(b"ledger.json")
        oid = self.run_git("hash-object", "-w", "link.json")
        self.run_git("update-index", "--add", "--cacheinfo", f"120000,{oid},link.json")
        current = self.commit(staged=True)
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
        (self.package / "src/lib.rs").write_text("pub fn x() -> u32 { 99 }\n", newline="\n")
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
