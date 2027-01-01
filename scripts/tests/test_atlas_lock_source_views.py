"""Real Git and Cargo coverage for immutable selected source views."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

from test_lockfile_regenerate import git

SCRIPT = Path(__file__).resolve().parent.parent / "atlas-lock-sweep.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("atlas_lock_source_views", SCRIPT)
sweep = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = sweep
SPEC.loader.exec_module(sweep)

A = "https://github.com/ryancinsight/Transaction-A.git"
B = "https://github.com/ryancinsight/transaction-b"
C = "https://github.com/ryancinsight/transaction-c"
C_ALTERNATE = "https://github.com/ryancinsight/Transaction-C"


def provider(repository: Path, name: str, version: str,
             dependencies: tuple[tuple[str, str, str], ...] = ()) -> str:
    (repository / "src").mkdir(exist_ok=True)
    (repository / "src/lib.rs").write_text("", encoding="utf-8")
    manifest = f'[package]\nname="{name}"\nversion="{version}"\nedition="2024"\n'
    if dependencies:
        manifest += "[dependencies]\n" + "".join(
            f'{package}={{git="{url}",version="{requirement}"}}\n'
            for package, url, requirement in dependencies
        )
    (repository / "Cargo.toml").write_text(manifest, encoding="utf-8")
    git(repository, "add", "Cargo.toml", "src/lib.rs")
    git(repository, "commit", "-qm", f"Record {version}")
    return git(repository, "rev-parse", "HEAD")


def transport(repositories: dict[str, Path]) -> dict[str, str]:
    return {
        **os.environ,
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": f"url.{repositories['a'].resolve().as_uri()}.insteadOf",
        "GIT_CONFIG_VALUE_0": A,
        "GIT_CONFIG_KEY_1": f"url.{repositories['b'].resolve().as_uri()}.insteadOf",
        "GIT_CONFIG_VALUE_1": B,
        "GIT_TERMINAL_PROMPT": "0",
    }


def source_plan(root: Path) -> tuple[sweep.Plan, dict[str, str]]:
    member = root / "repos" / "consumer"
    member.mkdir(parents=True)
    git(member, "init", "-q", "-b", "main")
    rev = provider(member, "consumer", "0.1.0")
    (root / ".gitmodules").write_text(
        f'[submodule "repos/consumer"]\npath = repos/consumer\nurl = {A}-consumer\n',
        encoding="utf-8",
    )
    caller = {key: value for key, value in os.environ.items()
              if not key.upper().startswith("GIT_CONFIG")}
    return sweep.Plan(member, rev, []), caller


class SourceEnvironmentTests(unittest.TestCase):
    def test_global_trust_and_inherited_process_config_can_coexist(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            views = root / "views"
            views.mkdir()
            global_config = root / "caller.gitconfig"
            # Deliberately fictional paths; do not serialize the host's configuration.
            if os.name == "nt":
                expected_path = "C:/fixture/shared repo"
                contents = b'[safe]\n\tdirectory = "C:/fixture/shared repo"\n'
            else:
                expected_path = "/fixture/shared repo"
                contents = b'[safe]\n\tdirectory = "/fixture/shared repo"\n'
            global_config.write_bytes(contents)
            original = global_config.read_bytes()
            plan, caller = source_plan(root)
            caller.update(GIT_CONFIG_GLOBAL=str(global_config), GIT_CONFIG_NOSYSTEM="1",
                          GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.abbrev",
                          GIT_CONFIG_VALUE_0="12")
            snapshot = caller.copy()
            selected_env, sources = sweep.selected_source_environment(plan, {}, [], views, caller)
            self.assertEqual(sources, {})
            self.assertEqual(
                sweep.source_config(selected_env, root),
                ([], [("safe.directory", expected_path)],
                 [("safe.directory", expected_path), ("core.abbrev", "12")]),
            )
            self.assertEqual(selected_env["GIT_CONFIG_COUNT"], "2")
            self.assertEqual(selected_env["GIT_CONFIG_KEY_1"], "core.abbrev")
            self.assertEqual(selected_env["GIT_CONFIG_VALUE_1"], "12")
            self.assertEqual(caller, snapshot)
            self.assertEqual(global_config.read_bytes(), original)


class SelectedSourceViewTests(unittest.TestCase):
    def test_absent_scopes_preserve_selection_without_local_trust(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            git(root, "init", "-q", "-b", "main")
            git(root, "config", "--local", "safe.directory", "*")
            git(root, "config", "--local", "url.file:///local.insteadOf", A)
            plan, caller = source_plan(root)
            views = root / "views"
            views.mkdir()
            caller.update(GIT_CONFIG_GLOBAL=str(root / "absent-user"),
                          GIT_CONFIG_SYSTEM=str(root / "absent-system"))
            scoped, sources = sweep.selected_source_environment(plan, {}, [], views, caller)
            self.assertEqual(sources, {})
            self.assertEqual(scoped["GIT_CONFIG_COUNT"], "0")
            self.assertEqual(Path(scoped["GIT_CONFIG_GLOBAL"]).read_bytes(), b"")

    def test_include_order_boolean_values_and_system_switch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan, caller = source_plan(root)
            system, user = root / "system", root / "user"
            system.write_text("[atlas]\n  option = first\n", encoding="utf-8")
            user.write_text("[include]\n  path = child\n[atlas]\n  option = last\n",
                            encoding="utf-8")
            (root / "child").write_text("[atlas]\n  flag\n  empty =\n", encoding="utf-8")
            caller.update(GIT_CONFIG_GLOBAL=str(user), GIT_CONFIG_SYSTEM=str(system))
            for switch in ("0", "false", "1", "true"):
                with self.subTest(switch=switch):
                    views = root / switch
                    views.mkdir()
                    caller["GIT_CONFIG_NOSYSTEM"] = switch
                    scoped, _ = sweep.selected_source_environment(plan, {}, [], views, caller)
                    entries = [(scoped[f"GIT_CONFIG_KEY_{i}"], scoped[f"GIT_CONFIG_VALUE_{i}"])
                               for i in range(int(scoped["GIT_CONFIG_COUNT"]))]
                    first = [("atlas.option", "first")] if switch in ("0", "false") else []
                    self.assertEqual(entries, first + [
                        ("atlas.flag", "true"), ("atlas.empty", ""), ("atlas.option", "last")
                    ])

    def test_malformed_scope_fails_before_writing_an_isolated_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan, caller = source_plan(root)
            bad = root / "broken"
            bad.write_text("[bad-section", encoding="utf-8")
            caller.update(GIT_CONFIG_GLOBAL=str(bad), GIT_CONFIG_SYSTEM=str(root / "missing"))
            with self.assertRaisesRegex(ValueError, "Git configuration"):
                sweep.selected_source_environment(plan, {}, [], root, caller)
            self.assertFalse((root / "isolated.gitconfig").exists())

    def test_process_trust_reset_applies_while_preparing_views(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan, caller = source_plan(root)
            system = root / "system"
            user = root / "user"
            shared = (root / "shared").resolve().as_posix()
            git(root, "config", "--file", str(system), "safe.directory", shared)
            git(root, "config", "--file", str(user), "safe.directory", "*")
            caller.update(GIT_CONFIG_SYSTEM=str(system), GIT_CONFIG_GLOBAL=str(user),
                          GIT_CONFIG_PARAMETERS="'safe.directory'=''")
            scoped, _ = sweep.selected_source_environment(plan, {}, [], root, caller)
            # View preparation runs before the numbered overrides are rebuilt.
            # Its isolated file must also preserve the caller’s final reset.
            trusted = sweep.lockfile.run_bounded(
                ["git", "config", "--file", scoped["GIT_CONFIG_GLOBAL"],
                 "--get-all", "safe.directory"], cwd=root, env=caller, deadline=30,
            )
            self.assertEqual(trusted.returncode, 0, trusted.stderr)
            self.assertEqual(trusted.stdout.splitlines(), [shared, "*", ""])

    def test_invalid_process_settings_stop_before_source_creation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan, caller = source_plan(root)
            caller.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(root / "missing"))
            for settings in (
                {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "atlas.order"},
                {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_VALUE_0": "missing key"},
                {"GIT_CONFIG_PARAMETERS": "'unterminated"},
            ):
                with self.subTest(settings=settings):
                    with self.assertRaisesRegex(ValueError, "Git configuration"):
                        sweep.selected_source_environment(plan, {}, [], root, caller | settings)
                    self.assertFalse((root / "isolated.gitconfig").exists())

    def test_competing_rewrites_cannot_defeat_selected_heads(self) -> None:
        with tempfile.TemporaryDirectory(prefix="selected-source-views-") as directory:
            root = Path(directory)
            repos = {
                "a": root / "repos/transaction-a",
                "b": root / "repos/transaction-b",
                "c": root / "repos/transaction-c",
                "consumer": root / "repos/consumer",
            }
            for repository in repos.values():
                repository.mkdir(parents=True)
                git(repository, "init", "-q", "-b", "main")

            (root / ".gitmodules").write_text(
                "".join(
                    f'[submodule "repos/{name}"]\npath = repos/{name}\nurl = {url}\n'
                    for name, url in (
                        ("transaction-a", A), ("transaction-b", B),
                        ("transaction-c", C), ("consumer", A + "-consumer"),
                    )
                ),
                encoding="utf-8",
            )
            provider(repos["b"], "transaction-b", "0.1.0")
            provider(repos["a"], "transaction-a", "0.1.0",
                     (("transaction-b", B, "=0.1.0"),))
            (repos["consumer"] / "src").mkdir()
            (repos["consumer"] / "src/lib.rs").write_text("", encoding="utf-8")
            (repos["consumer"] / "Cargo.toml").write_text(
                '[package]\nname="consumer"\nversion="0.1.0"\nedition="2024"\n'
                f'[dependencies]\ntransaction-a={{git="{A}"}}\n'
                f'transaction-b={{git="{B}"}}\n',
                encoding="utf-8",
            )
            generated = sweep.lockfile.run_outside_the_overlay(
                ["--config", "net.git-fetch-with-cli=true", "generate-lockfile"],
                repos["consumer"] / "Cargo.toml", env=transport(repos), deadline=60,
            )
            self.assertEqual(generated.returncode, 0, generated.stderr)
            git(repos["consumer"], "add", "Cargo.toml", "Cargo.lock", "src/lib.rs")
            git(repos["consumer"], "commit", "-qm", "Record old graph")

            selected = {
                "transaction-c": provider(repos["c"], "transaction-c", "0.1.0"),
                "transaction-b": provider(repos["b"], "transaction-b", "0.2.0"),
            }
            selected["transaction-a"] = provider(
                repos["a"], "transaction-a", "0.2.0",
                (("transaction-b", B, "=0.2.0"), ("transaction-c", C, "=0.1.0")),
            )
            alternate_a = provider(
                repos["a"], "transaction-a", "0.2.1",
                (("transaction-b", B, "=0.2.0"), ("transaction-c", C_ALTERNATE, "*")),
            )
            later_c = provider(repos["c"], "transaction-c", "0.2.0")
            provider(repos["b"], "transaction-b", "0.3.0")
            provider(repos["a"], "transaction-a", "0.3.0",
                     (("transaction-b", B, "=0.1.0"),))

            global_config = root / "global.gitconfig"
            global_config.write_text("[fetch]\n\tprune\n", encoding="utf-8")
            conflict = f"url.{repos['c'].resolve().as_uri()}.insteadOf"
            git(root, "config", "--file", str(global_config), conflict, C)
            git(root, "config", "--file", str(global_config), "protocol.version", "2")
            # A process include can supply the same conflicting rewrite as
            # direct entries. Unrelated values must retain Git’s scope order.
            include = root / "process config"
            git(root, "config", "--file", str(include), conflict, C)
            git(root, "config", "--file", str(include), "atlas.order", "included")
            git(root, "config", "--file", str(global_config), "atlas.order", "global")
            environment = transport(repos)
            environment.update({
                "GIT_CONFIG_COUNT": "4",
                "GIT_CONFIG_KEY_3": "include.path",
                "GIT_CONFIG_VALUE_3": include.resolve().as_posix(),
                "GIT_CONFIG_PARAMETERS": "'atlas.order'='last value'",
                "GIT_CONFIG_KEY_2": conflict,
                "GIT_CONFIG_VALUE_2": C,
                "GIT_CONFIG_GLOBAL": str(global_config),
            })
            lock_path = repos["consumer"] / "Cargo.lock"
            original_lock = lock_path.read_bytes()
            lock = original_lock.decode("utf-8")
            plan = sweep.Plan(repos["consumer"], git(repos["consumer"], "rev-parse", "HEAD"),
                              sweep.stale_packages(lock, selected))
            parent_environment = dict(os.environ)

            with tempfile.TemporaryDirectory(prefix="source-config-", dir=root) as views:
                scoped, _ = sweep.selected_source_environment(
                    plan, selected, list(plan.stale), Path(views), environment)
                preserved = sweep.lockfile.run_bounded(
                    ["git", "config", "--bool", "--get", "fetch.prune"],
                    cwd=root, env=scoped, deadline=30,
                )
                order = sweep.lockfile.run_bounded(
                    ["git", "config", "--get-all", "atlas.order"],
                    cwd=root, env=scoped, deadline=30,
                )
                self.assertEqual(order.returncode, 0, order.stderr)
                self.assertEqual(order.stdout.splitlines(), ["global", "included", "last value"])
            self.assertEqual((preserved.returncode, preserved.stdout.strip()), (0, "true"))

            self.assertIsNone(sweep.resolve_lock(plan, selected, repos["consumer"], environment))
            packages = {package.provider: package for package in sweep.locked_packages(
                lock_path.read_text(encoding="utf-8"))}
            self.assertEqual(
                {(package.version, package.rev, package.url) for package in packages.values()},
                {("0.2.0", selected["transaction-a"], A),
                 ("0.2.0", selected["transaction-b"], B),
                 ("0.1.0", selected["transaction-c"], C)},
            )

            lock_path.write_bytes(original_lock)
            wrong_c = {**selected, "transaction-a": alternate_a}
            wrong_environment = {**environment, "GIT_CONFIG_COUNT": "5",
                                 "GIT_CONFIG_KEY_4":
                                     f"url.{repos['c'].resolve().as_uri()}.insteadOf",
                                 "GIT_CONFIG_VALUE_4": C_ALTERNATE}
            wrong_plan = sweep.Plan(
                repos["consumer"], plan.base, sweep.stale_packages(lock, wrong_c))
            outcome = sweep.resolve_lock(
                wrong_plan, wrong_c, repos["consumer"], wrong_environment)
            self.assertIsInstance(outcome, sweep.Outcome)
            self.assertFalse(outcome.ok)
            self.assertIn(later_c[:8], outcome.detail)
            self.assertIn(selected["transaction-c"][:8], outcome.detail)
            self.assertIn("unsupported selected source URL", outcome.detail)
            self.assertEqual(lock_path.read_bytes(), original_lock)
            self.assertEqual(dict(os.environ), parent_environment)
            self.assertEqual(list((root / "repos").glob("lock-sources-*")), [])
