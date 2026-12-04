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
        env=publish_order.clean_process_env(),
    )
    return process.stdout


class PublishOrderTestCase(unittest.TestCase):
    def test_exact_gitlinks_ignore_dirty_provider_manifest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-publish-order-") as temp:
            root = Path(temp) / "atlas"
            provider = root / "repos" / "demo"
            provider.mkdir(parents=True)
            _git(provider, "init", "-q")
            _git(provider, "config", "user.email", "test@example.invalid")
            _git(provider, "config", "user.name", "Atlas Test")
            manifest = provider / "Cargo.toml"
            manifest.write_text(
                '[package]\nname = "committed-demo"\nversion = "0.1.0"\n',
                encoding="utf-8",
            )
            for directory, name in (
                ("café tools", "unicode-path"),
                ("notarget", "similar-directory"),
                ("target", "ignored-target"),
                ("worktrees", "ignored-worktree"),
            ):
                nested = provider / directory / "Cargo.toml"
                nested.parent.mkdir()
                nested.write_text(
                    f'[package]\nname = "{name}"\nversion = "0.1.0"\n', encoding="utf-8"
                )
            _git(provider, "add", ".")
            _git(provider, "commit", "-q", "-m", "initial")
            committed = _git(provider, "rev-parse", "HEAD").strip()

            root.mkdir(parents=True, exist_ok=True)
            _git(root, "init", "-q")
            _git(root, "config", "user.email", "test@example.invalid")
            _git(root, "config", "user.name", "Atlas Test")
            (root / ".gitmodules").write_text(
                '[submodule "demo"]\n\tpath = "repos/demo"\n\turl = https://example.invalid/demo.git\n',
                encoding="utf-8",
            )
            (root / "Cargo.toml").write_text("[workspace]\nmembers = []\n", encoding="utf-8")
            _git(root, "add", ".gitmodules", "Cargo.toml")
            _git(
                root,
                "update-index",
                "--add",
                "--cacheinfo",
                f"160000,{committed},repos/demo",
            )
            _git(root, "commit", "-q", "-m", "record")
            atlas_commit = _git(root, "rev-parse", "HEAD").strip()
            (root / ".gitmodules").write_text(
                '[submodule "demo"]\n\tpath = "repos/demo"\n\turl = https://example.invalid/demo.git\n'
                '[submodule "dirty"]\n\tpath = repos/dirty\n\turl = https://example.invalid/dirty.git\n',
                encoding="utf-8",
            )

            manifest.write_text(
                '[package]\nname = "dirty-demo"\nversion = "0.1.0"\n',
                encoding="utf-8",
            )

            worktree_packages, *_ = publish_order.load_graph(root)
            exact_packages, *_ = publish_order.load_graph(root, exact_gitlinks=True)

            self.assertIn("dirty-demo", worktree_packages)
            self.assertNotIn("committed-demo", worktree_packages)
            self.assertIn("committed-demo", exact_packages)
            self.assertNotIn("dirty-demo", exact_packages)
            self.assertEqual(
                set(exact_packages), {"committed-demo", "unicode-path", "similar-directory"}
            )
            self.assertEqual(
                exact_packages["committed-demo"]["manifest"],
                "repos/demo/Cargo.toml",
            )

            # Exact mode must fail on both an unreadable manifest and an
            # unpinned declared provider, with usable JSON diagnostics.
            malformed = provider / "malformed" / "Cargo.toml"
            malformed.parent.mkdir()
            malformed.write_bytes(b"\xff")
            _git(provider, "add", "malformed/Cargo.toml")
            _git(provider, "commit", "-q", "-m", "add unreadable manifest")
            bad_pin = _git(provider, "rev-parse", "HEAD").strip()
            _git(root, "add", ".gitmodules")
            _git(root, "update-index", "--cacheinfo", f"160000,{bad_pin},repos/demo")
            _git(root, "commit", "-q", "-m", "record incomplete inputs")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--json", "--exact-gitlinks"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            skipped = dict(json.loads(result.stdout)["skipped"])
            self.assertEqual(skipped["repos/dirty"], "no committed gitlink")
            self.assertIn("parse error", skipped["repos/demo/malformed/Cargo.toml"])


            result = self.run_exact(root, "--atlas-revision", atlas_commit)
            self.assertEqual(result.returncode, 0, result.stderr)
            graph = json.loads(result.stdout)
            self.assertEqual(
                {key: value for key, value in graph["snapshot"].items() if key != "manifest_objects"},
                {
                    "atlas_revision": atlas_commit,
                    "gitlinks": {"demo": committed},
                },
            )
            objects = graph["snapshot"]["manifest_objects"]
            self.assertEqual(objects["Cargo.toml"], _git(root, "rev-parse", f"{atlas_commit}:Cargo.toml").strip())
            self.assertEqual(objects["repos/demo/Cargo.toml"], _git(provider, "rev-parse", f"{committed}:Cargo.toml").strip())
            self.assertEqual(set(graph["packages"]), {"committed-demo", "unicode-path", "similar-directory"})

            # A pinned source missing from the object store must also fail closed.
            provider.rename(root.parent / "missing-provider")
            result = self.run_exact(root, "--atlas-revision", atlas_commit)
            self.assertEqual(result.returncode, 2, result.stderr)
            graph = json.loads(result.stdout)
            self.assertEqual(graph["snapshot"]["gitlinks"], {"demo": committed})
            self.assertEqual(graph["packages"], {})
            self.assertEqual(graph["skipped"][0][0], "repos/demo")

    @staticmethod
    def run_exact(root: Path, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(root), "--json",
             "--exact-gitlinks", *arguments],
            capture_output=True,
            text=True,
            env=publish_order.clean_process_env(),
        )

class TopoLayersTests(unittest.TestCase):
    def test_waves_keep_cycle_dependents_unresolved_and_ignore_unselected_edges(self) -> None:
        edges = {
            "c": {"a", "b"},
            "b": {"external"},
            "a": set(),
            "d": {"c", "b"},
            "cycle-1": {"cycle-2"},
            "cycle-2": {"cycle-1"},
            "blocked": {"cycle-2", "d"},
        }
        self.assertEqual(
            publish_order.topo_layers(set(edges), edges),
            ([["a", "b"], ["c"], ["d"]], ["blocked", "cycle-1", "cycle-2"]),
        )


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

    def test_nested_workspaces_keep_aliases_and_publication_settings_local(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".gitmodules").write_text('[submodule "demo"]\npath = repos/demo\n', encoding="utf-8")
            repo = root / "repos" / "demo"
            workspace = ('[workspace]\n[workspace.dependencies]\n'
                         'alias = {{ package = "{}", version = "0.1" }}\n[workspace.package]\n')
            package = ('[package]\nname = "{}"\nversion = "0.1.0"\n'
                       'publish.workspace = true\n')
            paths = {
                "Cargo.toml": workspace.format("outer-provider") + "publish = false\n",
                "nested/Cargo.toml": workspace.format("inner-provider") + "publish = true\n",
                "outer/Cargo.toml": package.format("outer") + '[dependencies]\nalias.workspace = true\n',
                "nested/inner/Cargo.toml": package.format("inner") + '[dependencies]\nalias.workspace = true\n',
                "nested/explicit/Cargo.toml": (package.format("explicit") + 'workspace = "../.."\n'
                                                '[dependencies]\nalias.workspace = true\n'),
                "outer-provider/Cargo.toml": '[package]\nname = "outer-provider"\nversion = "0.1.0"\n',
                "inner-provider/Cargo.toml": '[package]\nname = "inner-provider"\nversion = "0.1.0"\n',
            }
            for path, contents in paths.items():
                manifest = repo / path
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text(contents, encoding="utf-8")
            packages, _, required, *_ = publish_order.load_graph(root)
            self.assertEqual(required["outer"], {"outer-provider"})
            self.assertEqual(required["inner"], {"inner-provider"})
            self.assertEqual(required["explicit"], {"outer-provider"})
            self.assertFalse(packages["outer"]["publishable"])
            self.assertTrue(packages["inner"]["publishable"])
            self.assertFalse(packages["explicit"]["publishable"])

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
