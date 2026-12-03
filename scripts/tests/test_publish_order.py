#!/usr/bin/env python3
"""Tests for committed-gitlink publish graph attribution."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "publish-order.py"
sys.path.insert(0, str(SCRIPT.parent))

from atlas_git_process import clean_process_env

SPEC = importlib.util.spec_from_file_location("publish_order", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
publish_order = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish_order)


def _git(directory: Path, *arguments: str) -> str:
    process = subprocess.run(
        ["git", "-C", str(directory), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=clean_process_env(),
    )
    return process.stdout


class PublishOrderTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="atlas-publish-order-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.provider = self.root / "repos" / "demo"
        self.provider.mkdir(parents=True)
        for repository in (self.root, self.provider):
            _git(repository, "init", "-q")
            _git(repository, "config", "user.email", "test@example.invalid")
            _git(repository, "config", "user.name", "Atlas Test")
        self.gitmodules = self.root / ".gitmodules"
        self.gitmodules.write_text(
            '[submodule "demo"]\n\tpath = repos/demo\n\turl = https://example.invalid/demo.git\n',
            encoding="utf-8",
        )

    def write_manifest(self, relative: str, name: str) -> Path:
        manifest = self.provider / relative
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            f'[package]\nname = "{name}"\nversion = "0.1.0"\n', encoding="utf-8",
        )
        return manifest

    def record(self, *, pin: str | None = None) -> None:
        _git(self.provider, "add", ".")
        _git(self.provider, "commit", "-q", "-m", "initial")
        if pin is None:
            pin = _git(self.provider, "rev-parse", "HEAD").strip()
        _git(self.root, "add", ".gitmodules")
        _git(self.root, "update-index", "--add", "--cacheinfo", f"160000,{pin},repos/demo")
        _git(self.root, "commit", "-q", "-m", "record")

    def run_planner(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), *arguments],
            capture_output=True, text=True, encoding="utf-8", env=clean_process_env(),
        )

    def test_exact_gitlinks_ignore_dirty_provider_manifest(self) -> None:
        self.write_manifest("Cargo.toml", "committed-demo")
        self.record()
        with self.gitmodules.open("a", encoding="utf-8") as stream:
            stream.write('[submodule "other"]\n\tpath = repos/other\n\turl = https://example.invalid/other.git\n')
        self.write_manifest("../other/Cargo.toml", "uncommitted-member")
        self.write_manifest("Cargo.toml", "dirty-demo")
        worktree_packages, *_ = publish_order.load_graph(self.root)
        exact_packages, _, _, _, skipped, *_ = publish_order.load_graph(self.root, exact_gitlinks=True)

        self.assertEqual(set(worktree_packages), {"dirty-demo", "uncommitted-member"})
        self.assertEqual(skipped, [])
        self.assertEqual(set(exact_packages), {"committed-demo"})
        self.assertEqual(exact_packages["committed-demo"]["manifest"], "repos/demo/Cargo.toml")

    def test_exact_snapshot_preserves_unicode_and_prunes_only_directory_components(self) -> None:
        self.write_manifest("retarget/café crate/Cargo.toml", "kept")
        self.write_manifest("target/Cargo.toml", "ignored-target")
        self.write_manifest("nested/worktrees/Cargo.toml", "ignored-worktree")
        self.record()

        for exact in (False, True):
            with self.subTest(exact=exact):
                packages, _, _, _, skipped, *_ = publish_order.load_graph(self.root, exact_gitlinks=exact)
                self.assertEqual(skipped, [])
                self.assertEqual(set(packages), {"kept"})

    def test_unavailable_pin_and_missing_gitlink_fail_with_diagnostics(self) -> None:
        self.write_manifest("Cargo.toml", "demo")
        with self.gitmodules.open("a", encoding="utf-8") as stream:
            stream.write('[submodule "other"]\n\tpath = repos/other\n\turl = https://example.invalid/other.git\n')
        pin = "1" * 40
        self.record(pin=pin)

        json_report = self.run_planner("--exact-gitlinks", "--json")
        self.assertEqual(json_report.returncode, 2, json_report.stderr)
        unavailable = dict(json.loads(json_report.stdout)["skipped"])
        self.assertIn(pin, unavailable["repos/demo"])
        self.assertEqual(unavailable["repos/other"], "no committed gitlink")

        text_report = self.run_planner("--exact-gitlinks")
        self.assertEqual(text_report.returncode, 2, text_report.stderr)
        self.assertIn("INCOMPLETE", text_report.stdout)

    def test_invalid_toml_is_reported_in_json_for_both_sources(self) -> None:
        (self.provider / "Cargo.toml").write_text("[package", encoding="utf-8")
        self.record()

        for flags in ((), ("--exact-gitlinks",)):
            with self.subTest(flags=flags):
                report = self.run_planner("--json", *flags)
                self.assertEqual(report.returncode, 2, report.stderr)
                skipped = dict(json.loads(report.stdout)["skipped"])
                self.assertIn("parse error", skipped["repos/demo/Cargo.toml"])


class InheritedRenameTests(unittest.TestCase):
    """A workspace-inherited `package = "x"` rename must reach the order.

    Two indirections separate a dependency-table key from the registry name,
    and missing either drops an edge *silently* - a dropped edge produces a
    plausible earlier wave rather than an error, so the failure surfaces at
    publish time. `ares` is the witness that found this: its member manifest
    says `proteus.workspace = true` while the workspace root carries
    `package = "proteus-mat"`, so reading the member alone placed `ares-solid`
    a wave ahead of the crate it depends on.
    """

    ROOT = {
        "workspace": {
            "dependencies": {
                "proteus": {"package": "proteus-mat", "version": "0.1.0"},
                "plain": {"version": "1.0"},
            }
        }
    }

    def test_inherited_rename_resolves_to_the_registry_name(self) -> None:
        member = {"dependencies": {"proteus": {"workspace": True}}}
        names = publish_order.dependency_names(
            member, ("dependencies",), publish_order.workspace_dependency_table(self.ROOT)
        )
        self.assertEqual(names, {"proteus-mat"})

    def test_inherited_dependency_without_a_rename_keeps_its_key(self) -> None:
        member = {"dependencies": {"plain": {"workspace": True}}}
        names = publish_order.dependency_names(
            member, ("dependencies",), publish_order.workspace_dependency_table(self.ROOT)
        )
        self.assertEqual(names, {"plain"})

    def test_a_site_local_rename_still_wins(self) -> None:
        # `package` written at the use site is not inherited and must not be
        # overridden by the root's entry for the same key.
        member = {"dependencies": {"proteus": {"package": "other", "workspace": True}}}
        names = publish_order.dependency_names(
            member, ("dependencies",), publish_order.workspace_dependency_table(self.ROOT)
        )
        self.assertEqual(names, {"other"})

    def test_an_unknown_inherited_key_falls_back_to_itself(self) -> None:
        member = {"dependencies": {"absent": {"workspace": True}}}
        names = publish_order.dependency_names(
            member, ("dependencies",), publish_order.workspace_dependency_table(self.ROOT)
        )
        self.assertEqual(names, {"absent"})

    def test_optional_dependencies_are_skippable(self) -> None:
        # The required-only graph is what distinguishes a feature-gated cycle
        # from one in the dependencies every consumer gets.
        member = {
            "dependencies": {
                "proteus": {"workspace": True},
                "plain": {"workspace": True, "optional": True},
            }
        }
        root = publish_order.workspace_dependency_table(self.ROOT)
        self.assertEqual(
            publish_order.dependency_names(member, ("dependencies",), root),
            {"proteus-mat", "plain"},
        )
        self.assertEqual(
            publish_order.dependency_names(
                member, ("dependencies",), root, skip_optional=True
            ),
            {"proteus-mat"},
        )

    def test_a_manifest_without_a_workspace_table_yields_no_inheritance(self) -> None:
        self.assertEqual(publish_order.workspace_dependency_table({}), {})
        self.assertEqual(
            publish_order.workspace_dependency_table({"workspace": {"members": ["a"]}}), {}
        )


if __name__ == "__main__":
    unittest.main()
