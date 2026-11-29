#!/usr/bin/env python3
"""Tests for publishable Cargo manifest metadata validation."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "atlas-registry-metadata.py"
SPEC = importlib.util.spec_from_file_location("atlas_registry_metadata", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
registry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(registry)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class RegistryMetadataTestCase(unittest.TestCase):
    def test_manifest_discovery_ignores_only_relative_build_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp) / "worktrees" / "atlas"
            manifest = root / "repos" / "metis" / "Cargo.toml"
            _write(manifest, "[package]\nname = \"metis\"\n")

            with patch.object(registry, "REPO_ROOT", root):
                discovered = registry.manifests()

        self.assertEqual(discovered, [manifest])

    def test_root_package_resolves_its_workspace_metadata(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            manifest = root / "repos" / "metis" / "Cargo.toml"
            _write(
                manifest,
                """
[package]
name = "metis"
description.workspace = true
license.workspace = true

[workspace]
[workspace.package]
description = "A presentation host"
license = "MIT OR Apache-2.0"
""".lstrip(),
            )

            with patch.object(registry, "REPO_ROOT", root):
                violations, unverified = registry.check_manifest(manifest, set())

        self.assertEqual(violations, [])
        self.assertEqual(unverified, [])

    def test_member_resolves_metadata_from_ancestor_workspace(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            workspace = root / "repos" / "metis" / "Cargo.toml"
            member = root / "repos" / "metis" / "crates" / "core" / "Cargo.toml"
            _write(
                workspace,
                """
[workspace]
[workspace.package]
description = "A presentation host"
license = "MIT OR Apache-2.0"
""".lstrip(),
            )
            _write(
                member,
                """
[package]
name = "metis-core"
description.workspace = true
license.workspace = true
""".lstrip(),
            )

            with patch.object(registry, "REPO_ROOT", root):
                violations, unverified = registry.check_manifest(member, set())

        self.assertEqual(violations, [])
        self.assertEqual(unverified, [])

    def test_inherited_readme_resolves_from_workspace_root(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            workspace = root / "repos" / "metis" / "Cargo.toml"
            member = root / "repos" / "metis" / "crates" / "core" / "Cargo.toml"
            _write(root / "repos" / "metis" / "README.md", "workspace\n")
            _write(
                workspace,
                """
[workspace]
members = ["crates/core"]
[workspace.package]
readme = "README.md"
description = "A presentation host"
license = "MIT OR Apache-2.0"
""".lstrip(),
            )
            _write(
                member,
                """
[package]
name = "metis-core"
version = "0.1.0"
readme.workspace = true
description.workspace = true
license.workspace = true
""".lstrip(),
            )

            with patch.object(registry, "REPO_ROOT", root):
                violations, unverified = registry.check_manifest(member, set())

        self.assertEqual(violations, [])
        self.assertEqual(unverified, [])

    def test_explicit_readme_and_false_readme_use_package_root(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            workspace = root / "repos" / "metis" / "Cargo.toml"
            explicit = root / "repos" / "metis" / "crates" / "explicit" / "Cargo.toml"
            suppressed = root / "repos" / "metis" / "crates" / "suppressed" / "Cargo.toml"
            _write(workspace, "[workspace]\n")
            _write(
                explicit,
                """
[package]
name = "explicit"
version = "0.1.0"
readme = "README.md"
description = "An explicit package"
license = "MIT"
""".lstrip(),
            )
            _write(explicit.parent / "README.md", "package\n")
            _write(
                suppressed,
                """
[package]
name = "suppressed"
version = "0.1.0"
readme = false
description = "A package without a readme"
license = "MIT"
""".lstrip(),
            )

            with patch.object(registry, "REPO_ROOT", root):
                explicit_result = registry.check_manifest(explicit, set())
                suppressed_result = registry.check_manifest(suppressed, set())

        self.assertEqual(explicit_result, ([], []))
        self.assertEqual(suppressed_result, ([], []))

    def test_explicit_true_readme_uses_package_default_name(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            manifest = root / "repos" / "metis" / "Cargo.toml"
            _write(
                manifest,
                """
[package]
name = "metis"
version = "0.1.0"
readme = true
description = "A package"
license = "MIT"
""".lstrip(),
            )
            _write(manifest.parent / "README.md", "package\n")
            with patch.object(registry, "REPO_ROOT", root):
                self.assertEqual(registry.check_manifest(manifest, set()), ([], []))
            (manifest.parent / "README.md").unlink()
            with patch.object(registry, "REPO_ROOT", root):
                violations, _ = registry.check_manifest(manifest, set())

        self.assertEqual(len(violations), 1)
        self.assertIn("declared readme 'README.md' does not exist", violations[0])

    def test_readme_ownership_matches_cargo(self) -> None:
        # A declared path may survive metadata even when its target is missing.
        # The registry check additionally requires a packageable file.
        cases = [
            ("workspace", '"guides/intro.md"', "guides/intro.md"),
            ("workspace", "true", "README.md"),
            ("workspace", "false", None),
            ("package", '"guides/intro.md"', "guides/intro.md"),
            ("package", "true", "README.md"),
            ("package", "false", None),
        ]
        for owner, setting, filename in cases:
            for present in ((False, True) if filename else (False,)):
                with (
                    self.subTest(owner=owner, setting=setting, present=present),
                    tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp,
                ):
                    root = Path(temp).resolve()
                    member = root / "crates" / "core"
                    is_inherited = owner == "workspace"
                    workspace_field = f"readme = {setting}" if is_inherited else ""
                    member_field = "readme.workspace = true" if is_inherited else f"readme = {setting}"
                    _write(root / "Cargo.toml", f'[workspace]\nmembers = ["crates/core"]\n'
                           f'[workspace.package]\n{workspace_field}\n')
                    manifest = member / "Cargo.toml"
                    _write(manifest, '[package]\nname = "core"\nversion = "0.1.0"\n'
                           f'description = "Core"\nlicense = "MIT"\n{member_field}\n')
                    _write(member / "src/lib.rs", "")
                    expected = ((root if is_inherited else member) / filename) if filename else None
                    if present and expected is not None:
                        _write(expected, "documentation\n")
                    if filename:
                        # A file in the other directory cannot satisfy this declaration.
                        _write((member if is_inherited else root) / filename, "other\n")
                    cargo = subprocess.run(
                        ["cargo", "metadata", "--format-version", "1", "--no-deps", "--offline"],
                        cwd=root, capture_output=True, text=True, timeout=30,
                    )
                    with patch.object(registry, "REPO_ROOT", root):
                        violations, unverified = registry.check_manifest(manifest, set())
                    self.assertEqual(unverified, [])
                    if is_inherited and setting == "false":
                        self.assertNotEqual(cargo.returncode, 0)
                        self.assertIn("readme", cargo.stderr)
                        self.assertEqual(len(violations), 1)
                        self.assertIn("readme", violations[0])
                        continue
                    self.assertEqual(cargo.returncode, 0, cargo.stderr)
                    selected = json.loads(cargo.stdout)["packages"][0]["readme"]
                    self.assertEqual((member / selected).resolve() if selected else None, expected)
                    if filename and not present:
                        self.assertEqual(len(violations), 1)
                        self.assertIn(f"declared readme {filename!r} does not exist", violations[0])
                    else:
                        self.assertEqual(violations, [])

    def test_explicit_workspace_root_matches_cargo_and_missing_readme_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            workspace_root = root / "ws"
            member_root = root / "consumer" / "crates" / "core"
            workspace_manifest = workspace_root / "Cargo.toml"
            member_manifest = member_root / "Cargo.toml"
            _write(workspace_root / "README.md", "workspace\n")
            _write(
                workspace_manifest,
                """
[workspace]
members = ["../consumer/crates/core"]
[workspace.package]
readme = "README.md"
description = "A workspace"
license = "MIT"
""".lstrip(),
            )
            _write(
                member_manifest,
                """
[package]
name = "core"
version = "0.1.0"
workspace = "../../../ws"
readme.workspace = true
description.workspace = true
license.workspace = true
""".lstrip(),
            )

            _write(member_root / "src" / "lib.rs", "")
            metadata = subprocess.run(
                ["cargo", "metadata", "--format-version", "1", "--no-deps", "--offline"],
                cwd=workspace_root, capture_output=True, text=True, check=True, timeout=30,
            )
            readme = json.loads(metadata.stdout)["packages"][0]["readme"]
            self.assertEqual((member_root / readme).resolve(), (workspace_root / "README.md").resolve())
            with patch.object(registry, "REPO_ROOT", root):
                self.assertEqual(registry.check_manifest(member_manifest, set()), ([], []))
            (workspace_root / "README.md").unlink()
            with patch.object(registry, "REPO_ROOT", root):
                violations, _ = registry.check_manifest(member_manifest, set())

        self.assertEqual(len(violations), 1)
        self.assertIn("declared readme 'README.md' does not exist", violations[0])

    def test_deep_ancestor_workspace_matches_cargo(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            workspace_root = root / "ws"
            member_root = workspace_root.joinpath(*(["a"] * 8), "core")
            _write(workspace_root / "README.md", "workspace\n")
            _write(
                workspace_root / "Cargo.toml",
                """
[workspace]
members = ["a/a/a/a/a/a/a/a/core"]
[workspace.package]
version = "0.1.0"
readme = true
description = "A deep workspace"
license = "MIT"
""".lstrip(),
            )
            manifest = member_root / "Cargo.toml"
            _write(
                manifest,
                """
[package]
name = "core"
version.workspace = true
readme.workspace = true
description.workspace = true
license.workspace = true
""".lstrip(),
            )
            _write(member_root / "src" / "lib.rs", "pub fn value() {}\n")
            with patch.object(registry, "REPO_ROOT", root):
                violations, _ = registry.check_manifest(manifest, set())
            cargo = subprocess.run(
                ["cargo", "metadata", "--format-version", "1", "--no-deps"],
                cwd=workspace_root,
                capture_output=True,
                text=True,
            )

        self.assertEqual(violations, [])
        self.assertEqual(cargo.returncode, 0, cargo.stderr)

    def test_explicit_workspace_root_missing_is_reported(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            manifest = root / "consumer" / "core" / "Cargo.toml"
            _write(
                manifest,
                """
[package]
name = "core"
version = "0.1.0"
workspace = "../../missing"
readme.workspace = true
description = "A package"
license = "MIT"
""".lstrip(),
            )
            with patch.object(registry, "REPO_ROOT", root):
                violations, _ = registry.check_manifest(manifest, set())

        self.assertEqual(len(violations), 1)
        self.assertIn("no resolvable workspace root", violations[0])

    def test_inner_workspace_without_package_metadata_stops_ancestor_search(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            outer = root / "ws"
            member_root = outer / "inner" / "core"
            _write(outer / "README.md", "outer\n")
            _write(
                outer / "Cargo.toml",
                """
[workspace]
[workspace.package]
description = "Outer"
license = "MIT"
readme = true
""".lstrip(),
            )
            _write(
                member_root.parent / "Cargo.toml",
                "[workspace]\nmembers = [\"core\"]\n",
            )
            manifest = member_root / "Cargo.toml"
            _write(
                manifest,
                """
[package]
name = "core"
version = "0.1.0"
readme.workspace = true
description.workspace = true
license.workspace = true
""".lstrip(),
            )
            _write(member_root / "src" / "lib.rs", "pub fn value() {}\n")
            with patch.object(registry, "REPO_ROOT", root):
                violations, _ = registry.check_manifest(manifest, set())
            cargo = subprocess.run(
                ["cargo", "metadata", "--format-version", "1", "--no-deps"],
                cwd=member_root.parent,
                capture_output=True,
                text=True,
            )

        self.assertGreaterEqual(len(violations), 1)
        self.assertTrue(
            any("workspace package metadata declares no readme" in item for item in violations)
        )
        self.assertNotEqual(cargo.returncode, 0)
        self.assertIn("workspace.package", cargo.stderr)

    def test_inherited_readme_without_a_workspace_is_a_violation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            member = root / "repos" / "standalone" / "Cargo.toml"
            _write(
                member,
                """
[package]
name = "standalone"
version = "0.1.0"
readme.workspace = true
description = "A standalone package"
license = "MIT"
""".lstrip(),
            )
            with patch.object(registry, "REPO_ROOT", root):
                violations, _ = registry.check_manifest(member, set())
            cargo = subprocess.run(
                ["cargo", "metadata", "--format-version", "1", "--no-deps"],
                cwd=member.parent,
                capture_output=True,
                text=True,
            )

        self.assertEqual(len(violations), 1)
        self.assertIn("no resolvable workspace root", violations[0])
        self.assertNotEqual(cargo.returncode, 0)
        self.assertIn("workspace", cargo.stderr.lower())

    def test_workspace_false_readme_is_rejected_when_member_inherits_it(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-registry-") as temp:
            root = Path(temp)
            member = root / "crates" / "core"
            _write(
                root / "Cargo.toml",
                """
[workspace]
members = ["crates/core"]
[workspace.package]
readme = false
description = "A workspace"
license = "MIT"
""".lstrip(),
            )
            manifest = member / "Cargo.toml"
            _write(
                manifest,
                """
[package]
name = "core"
version = "0.1.0"
readme.workspace = true
description.workspace = true
license.workspace = true
""".lstrip(),
            )
            _write(member / "src" / "lib.rs", "pub fn value() {}\n")
            with patch.object(registry, "REPO_ROOT", root):
                violations, _ = registry.check_manifest(manifest, set())
            cargo = subprocess.run(
                ["cargo", "metadata", "--format-version", "1", "--no-deps"],
                cwd=root,
                capture_output=True,
                text=True,
            )

        self.assertEqual(len(violations), 1)
        self.assertIn("workspace package metadata declares no readme", violations[0])
        self.assertNotEqual(cargo.returncode, 0)
        self.assertIn("readme", cargo.stderr.lower())


if __name__ == "__main__":
    unittest.main()
