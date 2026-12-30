"""Unit tests for scripts/atlas-ci-align.py."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "atlas-ci-align.py"
SPEC = importlib.util.spec_from_file_location("atlas_ci_align", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
align = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = align
SPEC.loader.exec_module(align)


class RewriterTests(unittest.TestCase):
    def test_rewrite_shared_workflow_pins(self) -> None:
        old = "1" * 40
        new = "a" * 40
        src = (
            f"uses: ryancinsight/atlas/.github/workflows/lockfile-guard.yml@{old}\n"
            f"uses: ryancinsight/atlas/.github/workflows/other.yml@{old}\n"
        )
        out = align.rewrite_shared_workflow_pins(src, {"lockfile-guard.yml": new})
        self.assertIn(f"lockfile-guard.yml@{new}", out)
        self.assertIn(f"other.yml@{old}", out)

    def test_rewrite_action_pins(self) -> None:
        src = (
            "      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2\n"
            "      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065\n"
            "      - uses: Swatinem/rust-cache@23869a5bd66c73db3c0ac40331f3206eb23791dc # v2.9.1\n"
        )
        out = align.rewrite_action_pins(src)
        self.assertIn("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1", out)
        self.assertIn("actions/setup-python@5fda3b95a4ea91299a34e894583c3862153e4b97 # v7.0.0", out)
        self.assertIn("Swatinem/rust-cache@d1527c8f67ef9af357290475d4af4b0fab8f12e0 # v2.9.3", out)

    def test_ensure_rust_cache_save_if_with_and_without_with_block(self) -> None:
        no_with = (
            "      - uses: Swatinem/rust-cache@d1527c8f67ef9af357290475d4af4b0fab8f12e0\n"
            "      - run: cargo test\n"
        )
        once = align.ensure_rust_cache_save_if(no_with)
        self.assertIn("        with:\n          save-if: ${{ github.ref == 'refs/heads/main' }}\n", once)
        self.assertEqual(align.ensure_rust_cache_save_if(once), once)

        has_with = (
            "      - uses: Swatinem/rust-cache@d1527c8f67ef9af357290475d4af4b0fab8f12e0\n"
            "        with:\n"
            "          shared-key: ci\n"
        )
        once2 = align.ensure_rust_cache_save_if(has_with)
        self.assertIn("          save-if: ${{ github.ref == 'refs/heads/main' }}\n", once2)
        self.assertIn("          shared-key: ci\n", once2)
        self.assertEqual(align.ensure_rust_cache_save_if(once2), once2)

    def test_ensure_pr_concurrency_is_selective_and_idempotent(self) -> None:
        pr_wf = "name: CI\non:\n  push:\n    branches: [main]\n  pull_request:\n\njobs:\n  test:\n"
        updated = align.ensure_pr_concurrency(pr_wf, "demo", "ci")
        self.assertIn("concurrency:\n  group: demo-ci-${{ github.event_name == 'pull_request' && github.ref || github.sha }}\n", updated)
        self.assertEqual(align.ensure_pr_concurrency(updated, "demo", "ci"), updated)
        push_only = "name: Nightly\non:\n  push:\n    branches: [main]\njobs:\n  test:\n"
        self.assertEqual(align.ensure_pr_concurrency(push_only, "demo", "nightly"), push_only)


class AuditAndSyncTests(unittest.TestCase):
    def test_audit_detects_all_six_categories(self) -> None:
        old = "1" * 40
        new = "a" * 40
        workflows = {
            "ci.yml": (
                "name: CI\non:\n  pull_request:\njobs:\n  check:\n    steps:\n"
                f"      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683\n"
                "      - run: cargo test --workspace\n"
                f"  lock:\n    uses: ryancinsight/atlas/.github/workflows/lockfile-guard.yml@{old}\n"
            ),
            "extra.yml": (
                "name: Extra\non:\n  push:\njobs:\n  b:\n    steps:\n"
                "      - uses: Swatinem/rust-cache@d1527c8f67ef9af357290475d4af4b0fab8f12e0\n"
            ),
        }
        row = align.audit_member("demo", workflows, {"lockfile-guard.yml": new})
        self.assertEqual(row["stale_shared_workflows"], [f"ci.yml->lockfile-guard.yml@{old[:8]}"])
        self.assertEqual(row["missing_guard_workflows"], ["semver-gate.yml", "adr-index-guard.yml"])
        self.assertEqual(row["outdated_actions"], ["ci.yml:actions/checkout@11bd7190"])
        self.assertEqual(row["uncached_cargo_ci"], ["ci.yml"])
        self.assertEqual(row["rust_cache_missing_save_if"], ["extra.yml"])
        self.assertEqual(row["missing_concurrency"], ["ci.yml"])

    def test_release_is_not_a_required_guard(self):
        source = "uses: ryancinsight/atlas/.github/workflows/crates-publish-pending.yml@" + "a" * 40
        files = {"rust-release.yml": source}
        self.assertIn("release-identity.yml", align.audit_member("demo", files, {})["missing_guard_workflows"])
        self.assertEqual(align._rewrite_one("demo", "rust-release.yml", source, None, {}), source)
        files["release-identity.yml"] = "uses: ryancinsight/atlas/.github/actions/crates-identity@" + "b" * 40
        self.assertNotIn("release-identity.yml", align.audit_member("demo", files, {})["missing_guard_workflows"])

    def test_sync_dry_run_does_not_modify_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".gitmodules").write_text('[submodule "alpha"]\n\tpath = repos/alpha\n', encoding="utf-8")
            wf = root / "repos" / "alpha" / ".github" / "workflows" / "ci.yml"
            wf.parent.mkdir(parents=True)
            content = "name: CI\non:\n  pull_request:\njobs:\n  t:\n    steps:\n      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683\n"
            wf.write_text(content, encoding="utf-8")
            self.assertEqual(align.main(["--stack-root", str(root), "sync", "--all", "--include-actions", "--include-concurrency"]), 0)
            self.assertEqual(wf.read_text(encoding="utf-8"), content)


if __name__ == "__main__":
    unittest.main()
