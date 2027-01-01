"""Transport fixtures exercise admission and archive reuse across revisions."""
from dataclasses import asdict, replace
import hashlib
import json
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas_release_receipt as tool

from scripts.tests.test_atlas_release_archive import A, B, NAME, VERSION, REPO, PACKAGE_PATH, crate


class ReleaseReceipt(unittest.TestCase):
    def setUp(self):
        self.old = crate(A)
        self.receipt = tool.Receipt(
            REPO, NAME, VERSION, A, hashlib.sha256(self.old).hexdigest(),
            ".github/workflows/rust-release.yml", "1.95.0", "d" * 64, 11, 1, 12, 13, "c" * 64,
        )
        self.ledger = {"schema": 1, "receipts": [asdict(self.receipt)]}
        self.yanked = False
        self.owner = "ryancinsight"
        self.index_status = 200
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        if url.startswith("https://index.crates.io/"):
            return self.index_status, json.dumps({
                "name": NAME, "vers": VERSION, "cksum": self.receipt.checksum,
                "yanked": self.yanked,
            }).encode()
        if url.startswith("https://crates.io/api/"):
            return 200, json.dumps({"users": [{"login": self.owner}]}).encode()
        if url == tool.drift.CRATE_URL.format(name=NAME, version=VERSION):
            return 200, self.old
        raise AssertionError(f"unexpected registry request {url}")

    def verify(self, candidate=None, ancestor=lambda a, b: (a, b) == (A, B)):
        return tool.verify_reuse(self.receipt, B, candidate or crate(B), PACKAGE_PATH, ancestor,
                                 lambda *_: None, self.fetch)

    def test_a_to_b_reuse(self):
        admission = tool.select_receipt(json.dumps(self.ledger).encode(), REPO, NAME, VERSION)
        self.assertEqual(admission, self.verify())
        self.assertEqual(len(self.calls), 3)

    def test_missing_or_wrong_package_admission(self):
        for repo, package, version in ((REPO, NAME, "0.2.2"), (REPO, "other", VERSION),
                                       ("other/fixture", NAME, VERSION)):
            with self.assertRaisesRegex(ValueError, "no reviewed receipt"):
                tool.select_receipt(json.dumps(self.ledger).encode(), repo, package, version)
        self.assertEqual(self.calls, [])
    def test_duplicate_receipt_or_invalid_evidence(self):
        self.ledger["receipts"].append(asdict(self.receipt))
        with self.assertRaisesRegex(ValueError, "duplicate publication"):
            tool.select_receipt(json.dumps(self.ledger).encode(), REPO, NAME, VERSION)
        for record in (replace(self.receipt, receipt_job=0),
                       replace(self.receipt, evidence_sha256="not-a-digest")):
            self.ledger["receipts"] = [asdict(record)]
            with self.assertRaisesRegex(ValueError, "invalid publication"):
                tool.select_receipt(json.dumps(self.ledger).encode(), REPO, NAME, VERSION)
    def test_all_payload_changes_require_bump(self):
        for path in ("src/lib.rs", "build.rs", "Cargo.toml.orig", "Cargo.lock", "README.md"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "payload drift"):
                self.verify(crate(B, changes={path: (
                    f'version = 4\n[[package]]\nname = "{NAME}"\nversion = "{VERSION}"\n# changed\n'.encode()
                    if path == "Cargo.lock" else b"changed")}))
    def test_source_and_repository_controls(self):
        for candidate in (crate(A), crate(B, dirty=True), crate(B, version="0.2.2"), crate(B, path="wrong/path")):
            with self.assertRaisesRegex(ValueError, "identity or clean source"):
                self.verify(candidate)
        with self.assertRaisesRegex(ValueError, "ancestor"):
            self.verify(ancestor=lambda *_: False)
        self.owner = "someone-else"
        with self.assertRaisesRegex(ValueError, "owner"):
            self.verify()
    def test_index_receipt_and_outages_fail_closed(self):
        self.yanked = True
        with self.assertRaisesRegex(ValueError, "yanked"):
            self.verify()
        self.yanked = False
        self.index_status = 404
        with self.assertRaisesRegex(ValueError, "missing"):
            self.verify()
        self.index_status = 503
        with self.assertRaises(tool.drift.RegistryError):
            self.verify()
        self.index_status = 200
        self.old = crate(A, changes={"src/lib.rs": b"bad"})
        with self.assertRaisesRegex(ValueError, "archive checksum"):
            self.verify()
    def test_published_archive_source_must_match_ledger(self):
        self.old = crate("d" * 40)
        self.receipt = replace(self.receipt, checksum=hashlib.sha256(self.old).hexdigest())
        with self.assertRaisesRegex(ValueError, "identity or clean source"):
            self.verify()


    def test_bounded_registry_transport_reuses_no_redirect_provider(self):
        from unittest.mock import patch
        with patch.object(tool.identity, "read_url", return_value=(200, b"fixture")) as read:
            self.assertEqual(tool.fetch_bounded("https://index.crates.io/fi/xt/fixture"), (200, b"fixture"))
            read.assert_called_with("https://index.crates.io/fi/xt/fixture", tool.MAX_LEDGER)
            tool.fetch_bounded("https://static.crates.io/crates/fixture/fixture-0.2.1.crate")
            read.assert_called_with("https://static.crates.io/crates/fixture/fixture-0.2.1.crate", tool.MAX_ARCHIVE)


    def test_malformed_version_rejected(self):
        for version in ("0.2.1+.", "01.2.3", "0.2.3-01", "0.2.3-"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "invalid publication"):
                replace(self.receipt, version=version).validate()






if __name__ == "__main__":
    unittest.main()
