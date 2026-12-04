#!/usr/bin/env python3
"""Tests for what `atlas-lock-form.py` keeps: `status`, `restore` and the hook publisher.

The rule that judges a lock, the committed sweep, the staged check and
regeneration live in `lockfile.py` and are tested in `test_lockfile_form.py`
and `test_lockfile_check_staged.py`. What remains here acts on the stack as a
whole: it must find every tracked lock of the registered members and the
superproject, restore only locks the overlay alone rewrote, and publish hooks
without touching a checkout.
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import shutil
import socket
import io
import subprocess
import time
import sys
import os
import tempfile
import textwrap
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "atlas-lock-form.py"
_SPEC = importlib.util.spec_from_file_location("atlas_lock_form", SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_lock_form = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_lock_form)


STANDALONE = textwrap.dedent(
    """\
    version = 4

    [[package]]
    name = "member"
    version = "0.1.0"
    dependencies = ["eunomia"]

    [[package]]
    name = "eunomia"
    version = "0.8.0"
    source = "git+https://github.com/ryancinsight/eunomia#abc123"
    """
)

STRIPPED = textwrap.dedent(
    """\
    version = 4

    [[package]]
    name = "member"
    version = "0.1.0"
    dependencies = ["eunomia"]

    [[package]]
    name = "eunomia"
    version = "0.8.0"

    [[patch.unused]]
    name = "themis-topology"
    version = "0.3.0"
    """
)


class RestoreGuardTestCase(unittest.TestCase):
    def test_transitively_stripped_sibling_is_restorable(self) -> None:
        """Patching one crate to a path makes its whole workspace resolve by
        path, so siblings the `[patch]` table never names lose their source
        too. Eligibility follows the committed source, not the patch keys."""
        head = STANDALONE + (
            '\n[[package]]\nname = "eunomia-macros"\nversion = "0.8.0"\n'
            'source = "git+https://github.com/ryancinsight/eunomia#abc123"\n'
        )
        work = STRIPPED + (
            '\n[[package]]\nname = "eunomia-macros"\nversion = "0.8.0"\n'
        )
        self.assertTrue(_lock_form._strip_only(head, work))

    def test_moved_git_rev_is_not_restorable(self) -> None:
        """A first-party package repinned to a different rev is a real
        re-resolve, not the overlay dropping a source."""
        work = STANDALONE.replace("#abc123", "#deadbee")
        self.assertFalse(_lock_form._strip_only(STANDALONE, work))

    def test_pure_overlay_strip_is_restorable(self) -> None:
        self.assertTrue(_lock_form._strip_only(STANDALONE, STRIPPED))

    def test_patched_package_ahead_in_the_local_tree_is_restorable(self) -> None:
        """The local tree is routinely ahead of the pinned rev, so a patched
        package's version moves too. That is still pure churn."""
        ahead = STRIPPED.replace('version = "0.8.0"', 'version = "0.9.0"')
        self.assertTrue(_lock_form._strip_only(STANDALONE, ahead))

    def test_untouched_package_version_change_is_not_restorable(self) -> None:
        """A package the overlay does not patch changing version is a real
        re-resolve; restore must never discard it."""
        head = STANDALONE + '\n[[package]]\nname = "rand"\nversion = "0.8.0"\n'
        work = STRIPPED + '\n[[package]]\nname = "rand"\nversion = "0.9.0"\n'
        self.assertFalse(_lock_form._strip_only(head, work))

    def test_gained_source_is_not_restorable(self) -> None:
        """Churn only ever drops sources. A source the committed lock never
        carried means the working copy re-resolved for real."""
        work = STRIPPED.replace(
            'name = "eunomia"\nversion = "0.8.0"',
            'name = "eunomia"\nversion = "0.8.0"\n'
            'source = "git+https://github.com/ryancinsight/eunomia#deadbee"',
        )
        self.assertFalse(_lock_form._strip_only(STANDALONE, work))

    def test_residue_removal_is_not_restorable(self) -> None:
        """A working copy that repairs a residue-carrying committed lock must
        survive `restore`; churn only ever adds residue, never removes it."""
        self.assertFalse(_lock_form._strip_only(STRIPPED, STANDALONE))

    def test_added_untouched_package_is_not_restorable(self) -> None:
        added = STRIPPED + '\n[[package]]\nname = "rand"\nversion = "0.9.0"\n'
        self.assertFalse(_lock_form._strip_only(STANDALONE, added))


class HookCommitTestCase(unittest.TestCase):
    """`publish-hooks` builds on the default branch and touches no tree."""

    def _git(self, repo: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
            check=True, capture_output=True, encoding="utf-8",
        ).stdout.strip()

    @contextlib.contextmanager
    def _rollout_repositories(self, prefix: str):
        with tempfile.TemporaryDirectory(prefix=prefix) as temp:
            root = Path(temp)
            remote = root / "remote.git"
            seed = root / "seed"
            publisher = root / "publisher"
            remote.mkdir()
            seed.mkdir()
            self._git(remote, "init", "-q", "--bare")
            self._git(seed, "init", "-q", "-b", "main")
            (seed / "seed").write_text("seed\n", encoding="utf-8")
            self._git(seed, "add", "seed")
            self._git(seed, "commit", "-q", "-m", "seed")
            self._git(seed, "remote", "add", "origin", str(remote))
            self._git(seed, "push", "-q", "-u", "origin", "main")
            self._git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
            subprocess.run(
                ["git", "clone", "-q", str(remote), str(publisher)],
                check=True,
            )
            self._git(publisher, "config", "user.email", "t@t")
            self._git(publisher, "config", "user.name", "t")
            yield remote, seed, publisher

    def test_commit_carries_the_hooks_and_leaves_the_checkout_alone(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-publish-") as temp:
            root = Path(temp)
            repo = root / "member"
            repo.mkdir()
            self._git(repo, "init", "-q", "-b", "main")
            self._git(repo, "config", "core.autocrlf", "false")
            # `hook_commit` runs `commit-tree` without the `-c` identity this
            # helper passes; a CI runner has no global identity to fall back on.
            self._git(repo, "config", "user.email", "t@t")
            self._git(repo, "config", "user.name", "t")
            (repo / "lib.rs").write_text("one\n", encoding="utf-8")
            self._git(repo, "add", "lib.rs")
            self._git(repo, "commit", "-q", "-m", "seed")
            base = self._git(repo, "rev-parse", "HEAD")
            # A peer mid-edit: an unrelated branch checked out, dirt, and staging.
            self._git(repo, "switch", "-q", "-c", "peer")
            (repo / "lib.rs").write_text("peer dirt\n", encoding="utf-8")
            (repo / "staged.rs").write_text("staged\n", encoding="utf-8")
            self._git(repo, "add", "staged.rs")
            status_before = self._git(repo, "status", "--porcelain")
            hooks = root / "hooks"
            hooks.mkdir()
            (hooks / "pre-push").write_bytes(b"#!/bin/sh\r\nexit 0\n")

            commit = _lock_form.hook_commit(
                repo, base, [("pre-push", (hooks / "pre-push").read_bytes())], "ci: sync\n"
            )

            self.assertIsNotNone(commit)
            self.assertEqual(self._git(repo, "rev-parse", f"{commit}^"), base)
            listing = self._git(repo, "ls-tree", commit, ".githooks/pre-push")
            self.assertTrue(listing.startswith("100755 blob "), listing)
            blob = subprocess.run(
                ["git", "-C", str(repo), "cat-file", "blob", f"{commit}:.githooks/pre-push"],
                check=True, capture_output=True,
            ).stdout
            self.assertEqual(blob, b"#!/bin/sh\r\nexit 0\n", "bytes, not a re-encoded copy")
            self.assertEqual(self._git(repo, "ls-tree", "--name-only", commit, "lib.rs"), "lib.rs")
            self.assertEqual(self._git(repo, "show", f"{commit}:lib.rs"), "one")
            self.assertEqual(self._git(repo, "status", "--porcelain"), status_before)
            self.assertEqual(self._git(repo, "rev-parse", "--abbrev-ref", "HEAD"), "peer")

    def test_item_and_agent_are_actual_generated_commit_trailers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-publish-item-") as temp:
            repo = Path(temp) / "member"
            repo.mkdir()
            self._git(repo, "init", "-q", "-b", "main")
            self._git(repo, "config", "user.email", "t@t")
            self._git(repo, "config", "user.name", "t")
            (repo / "seed").write_text("seed\n", encoding="utf-8")
            self._git(repo, "add", "seed")
            self._git(repo, "commit", "-q", "-m", "seed")
            item = "ATLAS-MOIRAI-MAIN-DIVERGED-2026-10-05"
            agent = "codex:01a18859-2169-7173-b2bc-93fff6405cd1"
            message = _lock_form.hook_publish_message(
                "a109abb8ac02", [], item, agent
            )

            commit = _lock_form.hook_commit(
                repo,
                self._git(repo, "rev-parse", "HEAD"),
                [("pre-push", b"#!/bin/sh\nexit 0\n")],
                message,
            )

            self.assertIsNotNone(commit)
            body = self._git(repo, "show", "-s", "--format=%B", commit)
            parsed = subprocess.run(
                ["git", "interpret-trailers", "--parse"],
                input=body,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            self.assertEqual(
                parsed,
                f"Item: {item}\nIntegrator: {agent}\nAgent: {agent}",
            )
            with self.assertRaisesRegex(ValueError, "invalid agent ID"):
                _lock_form.hook_publish_message("a109abb8ac02", [], item, "codex")

    def test_trailer_block_is_the_last_paragraph_in_every_combination(self) -> None:
        item = "ATLAS-HOOK-PUBLISH-MESSAGE-20261114"
        agent = "claude:cf2e0cbc-7c49-4f1d-a26e-574e22b052af/469"
        lead = "claude:cf2e0cbc-7c49-4f1d-a26e-574e22b052af"
        cases = [
            (None, None, None, ""),
            (item, None, None, f"Item: {item}"),
            (None, agent, None, f"Integrator: {agent}\nAgent: {agent}"),
            (None, agent, lead, f"Integrator: {lead}\nAgent: {agent}"),
            (item, agent, lead, f"Item: {item}\nIntegrator: {lead}\nAgent: {agent}"),
        ]
        for retired in ([], ["scripts/lockfile.py"]):
            for given_item, given_agent, given_lead, expected in cases:
                with self.subTest(retired=retired, expected=expected):
                    message = _lock_form.hook_publish_message(
                        "example/atlas#7", retired, given_item, given_agent, given_lead
                    )
                    parsed = subprocess.run(
                        ["git", "interpret-trailers", "--parse"],
                        input=message, capture_output=True, text=True, check=True,
                    ).stdout.strip()
                    self.assertEqual(parsed, expected)
                    self.assertTrue(message.endswith("\n") and not message.endswith("\n\n"))
                    if expected:
                        body, separator, trailers = message[:-1].rpartition("\n\n")
                        self.assertEqual((separator, trailers), ("\n\n", expected))
                        self.assertFalse(body.endswith("\n"))
        with self.assertRaisesRegex(ValueError, "invalid agent ID"):
            _lock_form.hook_publish_message("example/atlas#7", [], None, agent, "codex")

    def test_unique_remote_rollout_head_is_not_overwritten(self) -> None:
        with self._rollout_repositories("atlas-publish-lease-") as repositories:
            remote, seed, publisher = repositories
            self._git(seed, "switch", "-q", "-c", _lock_form.PUBLISH_BRANCH)
            (seed / "unique").write_text("preserve\n", encoding="utf-8")
            self._git(seed, "add", "unique")
            self._git(seed, "commit", "-q", "-m", "unique rollout work")
            self._git(seed, "push", "-q", "origin", _lock_form.PUBLISH_BRANCH)
            remote_head = self._git(
                remote, "rev-parse", f"refs/heads/{_lock_form.PUBLISH_BRANCH}"
            )
            candidate = _lock_form.hook_commit(
                publisher,
                self._git(publisher, "rev-parse", "origin/main"),
                [("pre-push", b"#!/bin/sh\nexit 0\n")],
                "ci: sync\n",
            )
            self.assertIsNotNone(candidate)

            with self.assertRaisesRegex(RuntimeError, "unique remote work"):
                _lock_form.push_hook_branch(
                    publisher,
                    candidate,
                    _lock_form.PUBLISH_BRANCH,
                    b"#!/bin/sh\nexit 0\n",
                )

            self.assertEqual(
                self._git(
                    remote, "rev-parse", f"refs/heads/{_lock_form.PUBLISH_BRANCH}"
                ),
                remote_head,
            )

    def test_rollout_head_landed_on_default_can_be_superseded(self) -> None:
        with self._rollout_repositories("atlas-publish-landed-") as repositories:
            remote, seed, publisher = repositories
            base = self._git(publisher, "rev-parse", "origin/main")
            self._git(seed, "switch", "-q", "-c", _lock_form.PUBLISH_BRANCH)
            (seed / "landed").write_text("landed\n", encoding="utf-8")
            self._git(seed, "add", "landed")
            self._git(seed, "commit", "-q", "-m", "landed rollout work")
            self._git(seed, "push", "-q", "origin", _lock_form.PUBLISH_BRANCH)
            rollout_head = self._git(seed, "rev-parse", "HEAD")
            self._git(seed, "switch", "-q", "main")
            self._git(seed, "merge", "-q", "--no-ff", _lock_form.PUBLISH_BRANCH)
            self._git(seed, "push", "-q", "origin", "main")
            self._git(publisher, "fetch", "-q", "origin")
            candidate = _lock_form.hook_commit(
                publisher,
                base,
                [("pre-push", b"#!/bin/sh\nexit 0\n")],
                "ci: sync\n",
            )
            self.assertIsNotNone(candidate)

            _lock_form.push_hook_branch(
                publisher,
                candidate,
                _lock_form.PUBLISH_BRANCH,
                b"#!/bin/sh\nexit 0\n",
            )

            self.assertEqual(
                self._git(
                    remote, "rev-parse", f"refs/heads/{_lock_form.PUBLISH_BRANCH}"
                ),
                candidate,
            )
            self.assertEqual(
                self._git(remote, "merge-base", "--is-ancestor", rollout_head, "main"),
                "",
            )

    def test_publish_reads_the_committed_hooks_not_the_checkout(self) -> None:
        """A peer's uncommitted edit to the hook in a shared atlas checkout must
        not be what reaches the members."""
        with tempfile.TemporaryDirectory(prefix="atlas-publish-") as temp:
            atlas = Path(temp) / "atlas"
            hook = atlas / "scripts" / "git-hooks" / "pre-push"
            hook.parent.mkdir(parents=True)
            self._git(atlas, "init", "-q", "-b", "main")
            self._git(atlas, "config", "core.autocrlf", "false")
            hook.write_bytes(b"#!/bin/sh\nexit 0\n")
            self._git(atlas, "add", ".")
            self._git(atlas, "commit", "-q", "-m", "hooks")
            hook.write_bytes(b"#!/bin/sh\necho peer edit\n")

            hooks = _lock_form.committed_hooks(atlas, "main")

            self.assertEqual(hooks, [("pre-push", b"#!/bin/sh\nexit 0\n")])

    def test_a_member_already_carrying_the_hooks_needs_no_commit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-publish-") as temp:
            root = Path(temp)
            repo = root / "member"
            (repo / ".githooks").mkdir(parents=True)
            self._git(repo, "init", "-q", "-b", "main")
            (repo / ".githooks" / "pre-push").write_bytes(b"#!/bin/sh\nexit 0\n")
            self._git(repo, "add", ".githooks/pre-push")
            self._git(repo, "update-index", "--chmod=+x", ".githooks/pre-push")
            self._git(repo, "commit", "-q", "-m", "seed")
            hooks = root / "hooks"
            hooks.mkdir()
            (hooks / "pre-push").write_bytes(b"#!/bin/sh\nexit 0\n")

            commit = _lock_form.hook_commit(
                repo,
                self._git(repo, "rev-parse", "HEAD"),
                [("pre-push", (hooks / "pre-push").read_bytes())],
                "ci: sync\n",
            )

            self.assertIsNone(commit)

class HookDeploymentTestCase(unittest.TestCase):
    def test_selected_members_receive_exact_owned_hooks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-hooks-") as temp:
            repos = Path(temp)
            for member in ("alpha", "beta"):
                (repos / member / ".githooks").mkdir(parents=True)
                (repos / member / ".githooks/pre-push").write_bytes(b"previous\n")
            with patch.object(_lock_form, "REPOS", repos), patch.object(
                _lock_form, "registered_member_names", return_value=["alpha", "beta"]
            ):
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(Namespace(members=["alpha"], check=False)), 0
                )
                source = SCRIPT.parent / "git-hooks/pre-push"
                self.assertEqual(
                    (repos / "alpha/.githooks/pre-push").read_bytes(), source.read_bytes()
                )
                self.assertEqual(
                    (repos / "beta/.githooks/pre-push").read_bytes(), b"previous\n"
                )
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(Namespace(members=["alpha"], check=True)), 0
                )
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(Namespace(members=[], check=True)), 1
                )
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(Namespace(members=[], check=False)), 0
                )
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(Namespace(members=[], check=True)), 0
                )

    def test_selected_hook_does_not_touch_other_owned_hooks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-hooks-") as temp:
            repos = Path(temp)
            (repos / "alpha" / ".githooks").mkdir(parents=True)
            (repos / "alpha" / ".githooks" / "pre-push").write_bytes(b"previous\n")
            (repos / "alpha" / ".githooks" / "pre-commit").write_bytes(b"commit\n")
            with patch.object(_lock_form, "REPOS", repos), patch.object(
                _lock_form, "registered_member_names", return_value=["alpha"]
            ):
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(
                        Namespace(members=["alpha"], check=False, hook="pre-push")
                    ),
                    0,
                )
                self.assertEqual(
                    (repos / "alpha/.githooks/pre-push").read_bytes(),
                    (SCRIPT.parent / "git-hooks/pre-push").read_bytes(),
                )
                self.assertEqual(
                    (repos / "alpha/.githooks/pre-commit").read_bytes(), b"commit\n"
                )
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(
                        Namespace(members=["alpha"], check=False, hook="missing")
                    ),
                    2,
                )

    def test_unknown_member_is_rejected_before_writing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="atlas-hooks-") as temp:
            repos = Path(temp)
            with patch.object(_lock_form, "REPOS", repos), patch.object(
                _lock_form, "registered_member_names", return_value=["alpha"]
            ):
                self.assertEqual(
                    _lock_form.cmd_sync_hooks(Namespace(members=["../other"], check=False)),
                    2,
                )
                self.assertEqual(list(repos.iterdir()), [])


def owned_hook(label: str) -> bytes:
    """A pre-push that reports its label, each argument and its first stdin line."""
    return (
        "#!/usr/bin/env bash\n"
        "read -r line\n"
        f"printf '%s argc=%s' '{label}' \"$#\"\n"
        "printf ' [%s]' \"$@\"\n"
        "printf ' <%s>\\n' \"$line\"\n"
    ).encode()


# The stalled-write fixture's bound: twice the 60 s each run is given to
# finish, so it never releases early on a loaded host.
STALL_SECONDS = 120


def reap(run: subprocess.Popen) -> None:
    """Stop a shim run a failed test left behind, so none outlives the suite."""
    if run.poll() is None:
        run.kill()
    run.communicate(timeout=60)

class HookInstallTestCase(unittest.TestCase):
    """Members run the owned hooks as committed at the Atlas `origin/main`."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="atlas-hooks-")
        # First registered, so it runs last: after every run is reaped.
        self.addCleanup(self._tmp.cleanup)
        # A quote, a `$`, a backtick and a space: the shim names this path in bash.
        self.atlas = Path(self._tmp.name) / "at'l$as `x` y"
        self.repos = self.atlas / "repos"
        subprocess.run(["git", "init", "-q", str(self.atlas)], check=True)

    def git(self, repo: Path, *args: str, **kwargs) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, check=True, **kwargs,
        ).stdout.strip()

    def publish(
        self, hooks: dict[str, bytes], files: dict[str, bytes] | None = None
    ) -> None:
        """Move origin/main to a commit whose `scripts/git-hooks` is `hooks`.

        Built through a private index, so the checkout's branch, index and
        files stay where the test left them -- as a peer's would."""
        index = Path(self._tmp.name) / "publish-index"
        environment = {**os.environ, "GIT_INDEX_FILE": str(index)}
        index.unlink(missing_ok=True)
        entries = {
            f"scripts/git-hooks/{name}": ("100755", content)
            for name, content in hooks.items()
        }
        for name in (
            "pre_push_gate.py",
            "atlas_build_lock.py",
            "process_tree.py",
            "windows_process.py",
            "darwin_process.py",
        ):
            entries[f"scripts/{name}"] = (
                "100644",
                (SCRIPT.parent / name).read_bytes(),
            )
        entries.update(
            {path: ("100644", content) for path, content in (files or {}).items()}
        )
        for path, (mode, content) in entries.items():
            source = Path(self._tmp.name) / "publish-blob"
            source.write_bytes(content)
            blob = self.git(self.atlas, "hash-object", "-w", "--no-filters", str(source))
            self.git(
                self.atlas, "update-index", "--add", "--cacheinfo",
                f"{mode},{blob},{path}", env=environment,
            )
        tree = self.git(self.atlas, "write-tree", env=environment)
        parent = subprocess.run(
            ["git", "-C", str(self.atlas), "rev-parse", "--verify",
             "refs/remotes/origin/main"], capture_output=True, text=True,
        )
        parents = ["-p", parent.stdout.strip()] if parent.returncode == 0 else []
        commit = self.git(
            self.atlas, "-c", "user.name=t", "-c", "user.email=t@t",
            "commit-tree", tree, *parents, "-m", "publish",
        )
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", commit)

    def commit_peer_branch(self) -> None:
        """Check out a committed peer branch whose hooks differ, plus dirt."""
        hooks = self.atlas / "scripts" / "git-hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        (hooks / "pre-push").write_bytes(owned_hook("peer-branch"))
        self.git(self.atlas, "switch", "-q", "-c", "peer")
        self.git(self.atlas, "add", "scripts/git-hooks/pre-push")
        self.git(self.atlas, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "peer")
        (hooks / "pre-push").write_bytes(owned_hook("working-tree"))

    def member(self, name: str, hooks_path: str | None = None) -> Path:
        repo = self.repos / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        if hooks_path is not None:
            self.git(repo, "config", "core.hooksPath", hooks_path)
        return repo

    def install(self, members: list[str], *, code: int = 0) -> str:
        """Run the installer over `members`; assert its exit `code`, return its output."""
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), patch.object(_lock_form, "ROOT", self.atlas), patch.object(
            _lock_form, "REPOS", self.repos
        ), patch.object(_lock_form, "registered_member_names", return_value=members):
            self.assertEqual(_lock_form.cmd_install_hooks(Namespace()), code, stdout.getvalue())
        return stdout.getvalue()

    def run_hook(self, member: Path) -> str:
        """The member's pre-push as git runs it, through `core.hooksPath`, with
        a ref line on stdin. `GIT_DIR` is exported as some push contexts do;
        a shim reading it would look the hook up in the member. Git sends a
        hook's stdout to its own stderr."""
        stdin = Path(self._tmp.name) / "ref-lines"
        stdin.write_bytes(b"refs/heads/x 1111 refs/heads/x 0000\n")
        environment = {**os.environ, "GIT_DIR": str(member / ".git")}
        return subprocess.run(
            ["git", "-C", str(member), "hook", "run", f"--to-stdin={stdin}",
             "pre-push", "--", "origin", "my url"],
            capture_output=True, text=True, check=True, env=environment,
        ).stderr.strip()

    def shim_dir(self) -> Path:
        common = self.git(self.atlas, "rev-parse", "--path-format=absolute", "--git-common-dir")
        return Path(common) / "atlas-hooks"

    def runtime_dir(self, shims: Path) -> Path:
        source = self.git(
            self.atlas, "show-ref", "--verify", "--hash", "refs/remotes/origin/main"
        )
        return shims / "pre-push-runtime" / source

    def test_staged_bootstrap_supports_source_landing_and_rollback(self) -> None:
        self.publish({"pre-push": owned_hook("old-source")})
        incompatible_source = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        index = Path(self._tmp.name) / "old-source-index"
        environment = {**os.environ, "GIT_INDEX_FILE": str(index)}
        self.git(self.atlas, "read-tree", incompatible_source, env=environment)
        self.git(self.atlas, "update-index", "--force-remove", "scripts/pre_push_gate.py", env=environment)
        tree = self.git(self.atlas, "write-tree", env=environment)
        old_source = self.git(self.atlas, "-c", "user.name=t", "-c", "user.email=t@t",
                              "commit-tree", tree, "-p", incompatible_source, "-m", "Old source without bootstrap")
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", old_source)
        self.publish({"pre-push": owned_hook("new-source")})
        future_source = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", old_source)
        member = self.member("member")
        with (patch.object(_lock_form, "ROOT", self.atlas),
              patch.object(_lock_form, "REPOS", self.repos),
              patch.object(_lock_form, "registered_member_names", return_value=["member"]),
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(_lock_form.cmd_install_hooks(Namespace(source_ref=future_source)), 0)
        self.assertEqual(self.git(self.atlas, "rev-parse", "refs/remotes/origin/main"), old_source)
        with self.assertRaises(subprocess.CalledProcessError) as prelanding:
            self.run_hook(member)
        self.assertEqual(prelanding.exception.returncode, 1)
        self.assertIn("predates the installed process-owner floor", prelanding.exception.stderr)
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", future_source)
        self.assertIn("new-source", self.run_hook(member))
        self.publish({"pre-push": owned_hook("later-source")})
        self.assertIn("later-source", self.run_hook(member))
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", future_source)
        self.assertIn("new-source", self.run_hook(member))
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", incompatible_source)
        with self.assertRaises(subprocess.CalledProcessError) as refused:
            self.run_hook(member)
        self.assertEqual(refused.exception.returncode, 1)
        self.assertIn("predates the installed process-owner floor", refused.exception.stderr)
        self.assertNotIn("old-source", refused.exception.stderr)

    def test_members_run_origin_main_hooks_and_custom_paths_stay(self) -> None:
        self.publish({
            "pre-push": owned_hook("owned-1"),
            "pre-commit": b"#!/usr/bin/env bash\n",
            "rescue-push": b"#!/usr/bin/env bash\n",
        })
        self.commit_peer_branch()
        initial = {
            "unset": None,
            "copy": ".githooks",
            "tree": (self.atlas / "scripts" / "git-hooks").as_posix(),
            "running": (SCRIPT.parent / "git-hooks").as_posix(),
            "custom": "D:/elsewhere/hooks",
        }
        for name, value in initial.items():
            self.member(name, value)
        output = self.install(list(initial), code=1)
        self.assertIn("custom: core.hooksPath already set to D:/elsewhere/hooks; left alone", output)
        self.assertIn("left on their own core.hooksPath: custom", output)
        shims = self.shim_dir()
        configured = {
            name: self.git(self.repos / name, "config", "--local", "--get", "core.hooksPath")
            for name in initial
        }
        self.assertEqual(
            configured,
            {"unset": shims.as_posix(), "copy": shims.as_posix(), "tree": shims.as_posix(),
             "running": shims.as_posix(), "custom": "D:/elsewhere/hooks"},
        )
        # Git runs no `rescue-push`, so it gets no shim.
        self.assertEqual(
            sorted(p.name for p in shims.iterdir()),
            ["pre-commit", "pre-push", "pre-push-runtime"],
        )
        runtime = self.runtime_dir(shims)
        self.assertEqual(
            sorted(path.name for path in runtime.iterdir()),
            [
                "atlas_build_lock.py",
                "darwin_process.py",
                "pre_push_gate.py",
                "process_tree.py",
                "python",
                "windows_process.py",
            ],
        )
        self.assertEqual(
            (runtime / "pre_push_gate.py").read_bytes(),
            (SCRIPT.parent / "pre_push_gate.py").read_bytes(),
        )
        self.assertEqual(
            (runtime / "python").read_text(encoding="utf-8"),
            Path(sys.executable).resolve().as_posix(),
        )
        # Two arguments, the second holding a space, each passed whole.
        expected = "argc=2 [origin] [my url] <refs/heads/x 1111 refs/heads/x 0000>"
        self.assertEqual(self.run_hook(self.repos / "unset"), f"owned-1 {expected}")
        # A fetch that moves origin/main is all a member needs for the new copy.
        self.publish({"pre-push": owned_hook("owned-2"), "pre-commit": b"#!/usr/bin/env bash\n"})
        self.assertEqual(self.run_hook(self.repos / "tree"), f"owned-2 {expected}")
        self.assertEqual(len(list((shims / "blobs").iterdir())), 2)
        # A hook origin/main dropped loses its shim at the next install.
        self.publish({"pre-push": owned_hook("owned-2")})
        self.install(list(initial), code=1)
        self.assertEqual(
            sorted(p.name for p in shims.iterdir()),
            [".cache-locks", "blobs", "pre-push", "pre-push-runtime"],
        )

    def test_pre_push_refuses_before_git_when_the_supervisor_is_missing(self) -> None:
        """The installed timer owns even the shim's fetched-object lookups."""
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        (self.runtime_dir(shims) / "pre_push_gate.py").unlink()
        marker = Path(self._tmp.name) / "git-ran"
        fake_bin = Path(self._tmp.name) / "fake-bin"
        fake_bin.mkdir()
        fake_git = fake_bin / "git"
        fake_git.write_text(
            "#!/usr/bin/env bash\nprintf ran > \"$ATLAS_SHIM_GIT_MARKER\"\nexit 91\n",
            encoding="utf-8",
        )
        fake_git.chmod(0o755)

        run = self.run_shim(
            shims,
            path=str(fake_bin),
            ATLAS_SHIM_GIT_MARKER=str(marker),
        )
        output, error = run.communicate(b"", timeout=60)

        self.assertEqual((run.returncode, output), (1, b""), error.decode())
        self.assertIn("installed process-tree bootstrap is unavailable", error.decode())
        self.assertFalse(marker.exists())

    def test_pre_push_source_lookup_runs_inside_one_committed_owner(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        runtime = self.runtime_dir(shims)
        deadline = Path(self._tmp.name) / "deadline"
        (runtime / "process_tree.py").write_text(
            "import os\n"
            "from pathlib import Path\n"
            "import subprocess\n"
            "class ProcessTreeTimeout(Exception):\n"
            "    pass\n"
            "class ProcessTreeCleanupError(Exception):\n"
            "    pass\n"
            "def run(command, *, cwd=None, env=None, input=None, timeout):\n"
            "    Path(os.environ['ATLAS_TEST_DEADLINE']).write_text(str(timeout))\n"
            "    child_env = dict(env or os.environ)\n"
            "    child_env['ATLAS_TEST_BOUNDED'] = '1'\n"
            "    return subprocess.run(command, cwd=cwd, env=child_env, input=input, "
            "capture_output=True)\n",
            encoding="utf-8",
        )
        marker = Path(self._tmp.name) / "unbounded-git"
        fake_bin = Path(self._tmp.name) / "bounded-fake-bin"
        fake_bin.mkdir()
        fake_git = fake_bin / "git"
        fake_git.write_text(
            "#!/usr/bin/env bash\n"
            "if [ \"${ATLAS_TEST_BOUNDED:-}\" != 1 ]; then\n"
            "  printf unbounded > \"$ATLAS_TEST_UNBOUNDED_GIT\"\n"
            "  exit 92\n"
            "fi\n"
            "exec \"$ATLAS_TEST_REAL_GIT\" \"$@\"\n",
            encoding="utf-8",
        )
        fake_git.chmod(0o755)

        run = self.run_shim(
            shims,
            path=str(fake_bin),
            ATLAS_TEST_DEADLINE=str(deadline),
            ATLAS_TEST_UNBOUNDED_GIT=str(marker),
            ATLAS_TEST_REAL_GIT=shutil.which("git") or "git",
        )
        output, error = run.communicate(
            b"refs/heads/x 1111 refs/heads/x 0000\n", timeout=60
        )

        self.assertEqual(run.returncode, 0, error.decode())
        from pre_push_gate import DEADLINE_SECONDS

        self.assertEqual(
            deadline.read_text(encoding="utf-8"), str(DEADLINE_SECONDS)
        )
        self.assertFalse(marker.exists())
        self.assertIn(b"owned argc=2 [origin] [url]", output)

    def submodule_member(self, name: str) -> Path:
        """A member as the stack holds one: a submodule of the Atlas repository,
        its git directory under the Atlas `.git/modules`."""
        source = Path(self._tmp.name) / f"{name}-source"
        subprocess.run(["git", "init", "-q", str(source)], check=True)
        for file in ("a.txt", "b.txt"):
            (source / file).write_bytes(b"seed\n")
        self.git(source, "add", "a.txt", "b.txt")
        self.git(source, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed")
        self.git(self.atlas, "-c", "protocol.file.allow=always",
                 "submodule", "add", "-q", str(source), f"repos/{name}")
        return self.repos / name

    def hook_context(self, tree: Path, *command: str, git_dir: Path | None = None) -> dict[str, str]:
        """What the context hook saw when `command` ran in `tree`, with
        `git_dir` named explicitly when it cannot be found from `tree`."""
        location = ["-C", str(tree)]
        if git_dir is not None:
            location += [f"--git-dir={git_dir}", "--work-tree=."]
        result = subprocess.run(
            ["git", *location, "-c", "user.name=t", "-c", "user.email=t@t", *command],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        seen = dict(
            line[len("hook-"):].split("=", 1)
            for line in result.stderr.splitlines() if line.startswith("hook-")
        )
        self.assertEqual(sorted(seen), ["gitdir", "marker", "staged"], result.stderr)
        return seen

    def test_hooks_run_in_the_context_git_gave_them(self) -> None:
        """The shim looks the hook up in the Atlas repository but runs it in
        the member's: its git directory, its working directory and the index
        git named. `git commit -- <path>` hands pre-commit a temporary index
        holding only that path; a hook reading the default index would gate
        what is not being committed."""
        context = (
            b"#!/usr/bin/env bash\n"
            b"cat > /dev/null\n"
            b"printf 'hook-gitdir=%s\\n' \"$(git rev-parse --absolute-git-dir)\" >&2\n"
            b"printf 'hook-marker=%s\\n' \"$(cat .member-marker 2>/dev/null || echo none)\" >&2\n"
            b"printf 'hook-staged=%s\\n' \"$(git diff --cached --name-only | tr '\\n' ,)\" >&2\n"
        )
        self.publish({"pre-commit": context, "pre-push": context})
        member = self.submodule_member("alpha")
        lane = Path(self._tmp.name) / "alpha-lane"
        self.git(member, "worktree", "add", "-q", "-b", "lane", str(lane))
        self.install(["alpha"])
        remote = Path(self._tmp.name) / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        for tree, marker in ((member, "alpha"), (lane, "lane")):
            with self.subTest(tree=marker):
                (tree / ".member-marker").write_text(marker, encoding="utf-8")
                git_dir = Path(self.git(tree, "rev-parse", "--absolute-git-dir"))
                (tree / "a.txt").write_bytes(f"{marker} all\n".encode())
                seen = self.hook_context(tree, "commit", "-q", "-a", "-m", "all")
                self.assertTrue(Path(seen["gitdir"]).samefile(git_dir), seen)
                self.assertEqual((seen["marker"], seen["staged"]), (marker, "a.txt,"))
                (tree / "a.txt").write_bytes(f"{marker} only\n".encode())
                (tree / "b.txt").write_bytes(f"{marker} staged\n".encode())
                self.git(tree, "add", "b.txt")
                seen = self.hook_context(tree, "commit", "-q", "-m", "only", "--", "a.txt")
                self.assertEqual((seen["marker"], seen["staged"]), (marker, "a.txt,"))
                self.assertEqual(self.git(tree, "diff", "--cached", "--name-only"), "b.txt")
                seen = self.hook_context(tree, "push", "-q", str(remote), f"HEAD:refs/heads/{marker}")
                self.assertTrue(Path(seen["gitdir"]).samefile(git_dir), seen)
                self.assertEqual((seen["marker"], seen["staged"]), (marker, "b.txt,"))

    def test_a_git_directory_named_only_by_git_reaches_the_hook(self) -> None:
        """`--git-dir` names a repository the work tree cannot find: the hook
        finds it only through the `GIT_DIR` git exports to it."""
        context = (
            b"#!/usr/bin/env bash\n"
            b"printf 'hook-gitdir=%s\\n' \"$(git rev-parse --absolute-git-dir)\" >&2\n"
            b"printf 'hook-marker=%s\\n' \"$(cat .member-marker 2>/dev/null || echo none)\" >&2\n"
            b"printf 'hook-staged=%s\\n' \"$(git diff --cached --name-only | tr '\\n' ,)\" >&2\n"
        )
        self.publish({"pre-commit": context})
        shims = _lock_form.write_hook_shims(self.atlas)
        source = self.submodule_member("alpha")
        detached = Path(self._tmp.name) / "detached.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(source), str(detached)], check=True)
        self.git(detached, "config", "core.bare", "false")
        self.git(detached, "config", "core.hooksPath", shims.as_posix())
        tree = Path(self._tmp.name) / "detached-tree"
        tree.mkdir()
        subprocess.run(
            ["git", "-C", str(tree), f"--git-dir={detached}", "--work-tree=.", "checkout", "-q", "-f", "HEAD"],
            check=True,
        )
        (tree / ".member-marker").write_text("detached", encoding="utf-8")
        (tree / "a.txt").write_bytes(b"detached\n")
        seen = self.hook_context(tree, "commit", "-q", "-a", "-m", "detached", git_dir=detached)
        self.assertTrue(Path(seen["gitdir"]).samefile(detached), seen)
        self.assertEqual((seen["marker"], seen["staged"]), ("detached", "a.txt,"))

    def test_a_swapped_object_refuses_rather_than_runs(self) -> None:
        """`cat-file` reads whatever the object file holds; the shim hashes the
        copy it wrote, so a refusing hook whose object was replaced by a
        passing one refuses."""
        refusing = b"#!/usr/bin/env bash\necho refused >&2\nexit 3\n"
        self.publish({"pre-push": refusing})
        shims = _lock_form.write_hook_shims(self.atlas)
        blob = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main:scripts/git-hooks/pre-push")
        passing = Path(self._tmp.name) / "passing"
        passing.write_bytes(b"#!/usr/bin/env bash\necho PASSED\n")
        other = self.git(self.atlas, "hash-object", "-w", "--no-filters", str(passing))
        objects = Path(self.git(self.atlas, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "objects"
        target = objects / blob[:2] / blob[2:]
        target.chmod(0o644)
        target.write_bytes((objects / other[:2] / other[2:]).read_bytes())
        run = self.run_shim(shims)
        out, _ = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, out.decode()), (1, ""))
        self.assertEqual([p.name for p in (shims / "blobs").iterdir()], [])

    def test_a_replace_ref_does_not_redirect_the_hook(self) -> None:
        refusing = b"#!/usr/bin/env bash\necho refused >&2\nexit 3\n"
        self.publish({"pre-push": refusing})
        owned = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        self.publish({"pre-push": b"#!/usr/bin/env bash\necho PASSED\n"})
        passing = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", owned)
        self.git(self.atlas, "replace", owned, passing)
        shims = _lock_form.write_hook_shims(self.atlas)
        run = self.run_shim(shims, GIT_REPLACE_REF_BASE="refs/replace/")
        out, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, out.decode(), err.decode().strip()), (3, "", "refused"))

    def test_install_ignores_replace_refs(self) -> None:
        """A replace of origin/main's commit by one without `pre-push` would
        have the install delete that shim, and the push would run no gate."""
        refusing = b"#!/usr/bin/env bash\necho refused >&2\nexit 3\n"
        self.publish({"pre-push": refusing, "pre-commit": b"#!/usr/bin/env bash\n"})
        owned = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        self.publish({"pre-commit": b"#!/usr/bin/env bash\n"})
        self.git(self.atlas, "replace", owned, self.git(self.atlas, "rev-parse", "refs/remotes/origin/main"))
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", owned)
        self.member("alpha")
        self.install(["alpha"])
        shims = self.shim_dir()
        self.assertEqual(
            sorted(p.name for p in shims.iterdir()),
            ["pre-commit", "pre-push", "pre-push-runtime"],
        )
        run = self.run_shim(shims)
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, err.decode().strip()), (3, "refused"))

    def test_a_branch_named_like_the_source_ref_is_never_used(self) -> None:
        """With origin/main gone, `rev-parse` would resolve a local branch named
        `refs/remotes/origin/main`; the shim refuses instead."""
        self.publish({"pre-push": b"#!/usr/bin/env bash\necho refused >&2\nexit 3\n"})
        shims = _lock_form.write_hook_shims(self.atlas)
        self.publish({"pre-push": b"#!/usr/bin/env bash\necho PASSED\n"})
        passing = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        self.git(self.atlas, "update-ref", "-d", "refs/remotes/origin/main")
        self.git(self.atlas, "update-ref", "refs/heads/refs/remotes/origin/main", passing)
        run = self.run_shim(shims)
        out, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, out.decode()), (1, ""), err.decode())
        self.assertIn("has no scripts/git-hooks/pre-push", err.decode())

    def test_an_exported_shellopts_reaches_the_hook_unchanged(self) -> None:
        """Bash re-exports an inherited SHELLOPTS with its current options, so
        the hook sees the caller's options -- neither the shim's own
        `set -euo pipefail` nor a reset of them -- and the caller's
        `noclobber` cannot stop the shim writing its cache."""
        hook = b'#!/usr/bin/env bash\necho "$-|$SHELLOPTS" >&2\nexit 3\n'
        self.publish({"pre-push": hook})
        shims = _lock_form.write_hook_shims(self.atlas)
        direct_file = Path(self._tmp.name) / "direct-hook"
        direct_file.write_bytes(hook)
        for exported in (
            "braceexpand:hashall:interactive-comments",
            "braceexpand:errexit:hashall:interactive-comments:noclobber:nounset:pipefail",
        ):
            with self.subTest(exported=exported):
                # Each run fetches the blob afresh, so `noclobber` meets the
                # write into the shim's temporary file.
                shutil.rmtree(shims / "blobs", ignore_errors=True)
                options = {"SHELLOPTS": exported}
                direct = subprocess.run(
                    ["bash", str(direct_file)], capture_output=True, env={**os.environ, **options},
                )
                run = self.run_shim(shims, **options)
                _, err = run.communicate(b"", timeout=60)
                self.assertEqual((direct.returncode, run.returncode), (3, 3))
                self.assertEqual(err.decode().strip(), direct.stderr.decode().strip())
                self.assertEqual("errexit" in err.decode(), "errexit" in exported)

    def config(self, repo: Path, key: str) -> str | None:
        """`repo`'s own local value of `key`, `None` when it holds none."""
        result = subprocess.run(
            ["git", "-C", str(repo), "config", "--local", "--get", key],
            capture_output=True, text=True,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def test_install_writes_the_member_under_an_inherited_git_dir(self) -> None:
        """`GIT_DIR` in the installer's environment names another repository;
        git honours it over `-C`, so an unscrubbed call would configure that
        repository and report the member installed."""
        self.publish({"pre-push": owned_hook("owned")})
        member = self.member("alpha")
        stranger = Path(self._tmp.name) / "stranger"
        subprocess.run(["git", "init", "-q", str(stranger)], check=True)
        with patch.dict(os.environ, {"GIT_DIR": str(stranger / ".git")}):
            self.install(["alpha"])
        self.assertEqual(self.config(member, "core.hooksPath"), self.shim_dir().as_posix())
        self.assertIsNone(self.config(stranger, "core.hooksPath"))
        self.assertEqual(
            self.config(self.atlas, "core.hooksPath"), self.shim_dir().as_posix()
        )

    def test_one_hooks_path_in_any_spelling_is_ours_and_retargeted(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shims = self.shim_dir()
        spellings = {"trailing-slash": shims.as_posix() + "/"}
        if os.name == "nt":
            spellings["backslashes"] = str(shims)
            spellings["drive-case"] = shims.as_posix()[0].swapcase() + shims.as_posix()[1:]
        for name, value in spellings.items():
            self.member(name, value)
        self.install(list(spellings))
        self.assertEqual(
            {name: self.config(self.repos / name, "core.hooksPath") for name in spellings},
            {name: shims.as_posix() for name in spellings},
        )

    def test_a_directory_that_is_not_its_own_repository_is_refused(self) -> None:
        """git resolves an empty `repos/<member>` to the Atlas repository, and one
        inside another repository to that one, so the write would overwrite the
        umbrella's, or the other repository's, own `core.hooksPath`."""
        self.publish({"pre-push": owned_hook("owned")})
        self.git(self.atlas, "config", "--local", "core.hooksPath", _lock_form.MEMBER_HOOK_COPY)
        (self.repos / "ghost").mkdir(parents=True)
        outer = self.member("outer", "D:/elsewhere/hooks")
        (outer / "inner").mkdir()
        real = self.member("real")
        output = self.install(["ghost", "outer/inner", "real"], code=1)
        for refused in ("ghost", "outer/inner"):
            (line,) = [text for text in output.splitlines() if text.startswith(f"{refused}:")]
            self.assertIn("is not a repository of its own", line)
        # `.githooks` is a value the installer retargets, so only the refusal
        # keeps it.
        self.assertEqual(self.config(self.atlas, "core.hooksPath"), self.shim_dir().as_posix())
        self.assertEqual(self.config(outer, "core.hooksPath"), "D:/elsewhere/hooks")
        self.assertEqual(self.config(real, "core.hooksPath"), self.shim_dir().as_posix())
        self.assertIn("2 failed", output)

    def test_allexport_does_not_leak_the_shims_variables_into_the_hook(self) -> None:
        """With `allexport` inherited, every assignment the shim makes and its
        lookup function would reach the hook's environment; the hook
        still sees the option itself."""
        self.publish({"pre-push": b"#!/usr/bin/env bash\nenv >&2\nexit 3\n"})
        shims = _lock_form.write_hook_shims(self.atlas)
        run = self.run_shim(shims, SHELLOPTS="allexport:braceexpand:hashall:interactive-comments")
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual(run.returncode, 3, err.decode())
        seen = dict(
            line.split("=", 1) for line in err.decode().splitlines() if "=" in line
        )
        leaked = {name for name in seen if "__atlas_shim_" in name}
        self.assertEqual(leaked, set())
        self.assertIn("allexport", seen["SHELLOPTS"].split(":"))

    def test_a_caller_variable_named_like_a_shim_variable_reaches_the_hook_unchanged(self) -> None:
        self.publish({"pre-push": b"#!/usr/bin/env bash\nenv >&2\nexit 3\n"})
        shims = _lock_form.write_hook_shims(self.atlas)
        caller = {
            "cache": "c", "commit": "m", "blob": "b", "partial": "p",
            "caller_options": "o", "atlas_git": "g",
        }
        run = self.run_shim(shims, **caller)
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual(run.returncode, 3, err.decode())
        seen = dict(line.split("=", 1) for line in err.decode().splitlines() if "=" in line)
        self.assertEqual({name: seen.get(name) for name in caller}, caller)

    def test_install_writes_the_member_under_an_inherited_common_dir_and_work_tree(self) -> None:
        """`GIT_COMMON_DIR` names the umbrella's git directory: git would read and
        write its configuration for every member and report them installed."""
        self.publish({"pre-push": owned_hook("owned")})
        members = [self.member("alpha"), self.member("beta")]
        inherited = {
            "GIT_COMMON_DIR": str(self.atlas / ".git"),
            "GIT_WORK_TREE": str(self.atlas),
            "GIT_OBJECT_DIRECTORY": str(self.atlas / ".git" / "objects"),
        }
        with patch.dict(os.environ, inherited):
            output = self.install(["alpha", "beta"])
        self.assertIn("installed in 2 member(s)", output)
        self.assertEqual(
            [self.config(member, "core.hooksPath") for member in members],
            [self.shim_dir().as_posix()] * 2,
        )
        self.assertEqual(
            self.config(self.atlas, "core.hooksPath"), self.shim_dir().as_posix()
        )

    def test_git_result_ignores_an_inherited_index_and_honours_a_named_one(self) -> None:
        member = self.member("alpha")
        foreign, named = Path(self._tmp.name) / "foreign-index", Path(self._tmp.name) / "named-index"
        locate = ("rev-parse", "--path-format=absolute", "--git-path", "index")
        with patch.dict(os.environ, {"GIT_INDEX_FILE": str(foreign)}):
            inherited = _lock_form.git_in(member, *locate)
            explicit = _lock_form.git_in(member, *locate, index=named)
        self.assertEqual(Path(inherited).resolve(), (member / ".git" / "index").resolve())
        self.assertEqual(Path(explicit).resolve(), named.resolve())

    def test_a_member_sharing_the_umbrellas_git_directory_is_refused(self) -> None:
        """Both a linked working tree of the Atlas repository and a directory whose
        `.git` file names its git directory resolve to a top level of their own
        yet share the umbrella's configuration, so a write there is a write to
        the umbrella's `core.hooksPath`."""
        self.publish({"pre-push": owned_hook("owned")})
        self.git(self.atlas, "-c", "user.name=t", "-c", "user.email=t@t",
                 "commit", "-q", "--allow-empty", "-m", "base")
        self.git(self.atlas, "config", "--local", "core.hooksPath", _lock_form.MEMBER_HOOK_COPY)
        self.repos.mkdir(parents=True)
        self.git(self.atlas, "worktree", "add", "-q", "--detach", str(self.repos / "linked"))
        pointer = self.repos / "pointer"
        pointer.mkdir()
        (pointer / ".git").write_text(f"gitdir: {(self.atlas / '.git').as_posix()}\n", encoding="utf-8")
        output = self.install(["linked", "pointer"], code=1)
        for member in ("linked", "pointer"):
            (line,) = [text for text in output.splitlines() if text.startswith(f"{member}:")]
            self.assertIn("is not a repository of its own", line)
        self.assertEqual(self.config(self.atlas, "core.hooksPath"), self.shim_dir().as_posix())
        self.assertIn("2 failed", output)

    def test_a_failed_read_of_a_members_hooks_path_leaves_it_untouched(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        member = self.member("alpha", "D:/elsewhere/hooks")
        real = _lock_form.git_result

        def failing(repo, *args, **kwargs):
            if "--get" in args and repo.name == "alpha":
                return _lock_form.GitProcessResult(args, 128, b"", b"fatal: bad config line 3")
            return real(repo, *args, **kwargs)

        with patch.object(_lock_form, "git_result", side_effect=failing):
            output = self.install(["alpha"], code=1)
        self.assertIn("alpha: FAILED to read core.hooksPath: fatal: bad config line 3", output)
        self.assertEqual(self.config(member, "core.hooksPath"), "D:/elsewhere/hooks")

    def test_a_callers_exported_function_named_atlas_reaches_the_hook(self) -> None:
        self.publish({"pre-push": b"#!/usr/bin/env bash\natlas >&2\nexit 3\n"})
        shims = _lock_form.write_hook_shims(self.atlas)
        run = self.run_shim(shims, **{"BASH_FUNC_atlas%%": "() { echo caller-atlas; }"})
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, err.decode().strip()), (3, "caller-atlas"))

    def test_an_inherited_xtrace_traces_the_hook_and_not_the_shim(self) -> None:
        hook = b"#!/usr/bin/env bash\necho hook-ran >&2\nexit 3\n"
        self.publish({"pre-push": hook})
        shims = _lock_form.write_hook_shims(self.atlas)
        direct_file = Path(self._tmp.name) / "direct-hook"
        direct_file.write_bytes(hook)
        options = {"SHELLOPTS": "braceexpand:hashall:interactive-comments:xtrace"}
        direct = subprocess.run(
            ["bash", str(direct_file)], capture_output=True, env={**os.environ, **options},
        )
        run = self.run_shim(shims, **options)
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual((direct.returncode, run.returncode), (3, 3))
        direct_lines = direct.stderr.decode().splitlines()
        self.assertIn("+ echo hook-ran", direct_lines)
        # The hook's trace is the direct run's; the shim adds only its exec.
        extra = [line for line in err.decode().splitlines() if line not in direct_lines]
        self.assertEqual(len(extra), 1, extra)
        self.assertTrue(extra[0].startswith("+ exec "), extra)
        self.assertEqual([line for line in err.decode().splitlines() if line in direct_lines], direct_lines)

    def test_install_reads_only_the_exact_source_ref(self) -> None:
        """With origin/main gone, `rev-parse` would resolve a local branch named
        `refs/remotes/origin/main`; the install refuses and leaves the shims."""
        self.publish({"pre-push": owned_hook("owned")})
        self.member("alpha")
        self.install(["alpha"])
        self.publish({"pre-commit": b"#!/usr/bin/env bash\n"})
        other = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        self.git(self.atlas, "update-ref", "-d", "refs/remotes/origin/main")
        self.git(self.atlas, "update-ref", "refs/heads/refs/remotes/origin/main", other)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), patch.object(_lock_form, "ROOT", self.atlas), \
                patch.object(_lock_form, "REPOS", self.repos), \
                patch.object(_lock_form, "registered_member_names", return_value=["alpha"]):
            self.assertEqual(_lock_form.cmd_install_hooks(Namespace()), 1)
        self.assertIn("fetch it first", stdout.getvalue())
        self.assertEqual(
            sorted(p.name for p in self.shim_dir().iterdir()),
            ["pre-push", "pre-push-runtime"],
        )

    def test_install_reads_the_source_ref_in_the_atlas_repository(self) -> None:
        """An inherited `GIT_DIR` naming another repository must not divert the
        lookup of origin/main."""
        self.publish({"pre-push": owned_hook("owned")})
        stranger = Path(self._tmp.name) / "stranger"
        subprocess.run(["git", "init", "-q", str(stranger)], check=True)
        with patch.dict(os.environ, {"GIT_DIR": str(stranger / ".git")}):
            commit = _lock_form.hook_source_commit(self.atlas)
        self.assertEqual(commit, self.git(self.atlas, "rev-parse", "refs/remotes/origin/main"))

    def test_install_removes_and_reports_a_shim_origin_main_dropped(self) -> None:
        self.publish({"pre-push": owned_hook("owned"), "pre-commit": b"#!/usr/bin/env bash\n"})
        _lock_form.write_hook_shims(self.atlas)
        self.publish({"pre-push": owned_hook("owned")})
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            shims = _lock_form.write_hook_shims(self.atlas)
        self.assertEqual(
            sorted(p.name for p in shims.iterdir()),
            ["pre-push", "pre-push-runtime"],
        )
        self.assertEqual(
            stdout.getvalue().splitlines(),
            ["install-hooks: removed the pre-commit shim; "
             "refs/remotes/origin/main has no scripts/git-hooks/pre-commit"],
        )

    def test_a_crlf_cache_copy_is_rewritten_under_autocrlf(self) -> None:
        """`core.autocrlf` hashes a CRLF file as its LF blob; the cache check
        hashes raw bytes, so the converted copy is rewritten before it runs."""
        self.git(self.atlas, "config", "core.autocrlf", "true")
        refusing = b"#!/usr/bin/env bash\necho refused >&2\nexit 3\n"
        self.publish({"pre-push": refusing})
        shims = _lock_form.write_hook_shims(self.atlas)
        run = self.run_shim(shims)
        run.communicate(b"", timeout=60)
        (cached,) = (shims / "blobs").iterdir()
        cached.write_bytes(refusing.replace(b"\n", b"\r\n"))
        run = self.run_shim(shims)
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, err.decode().strip()), (3, "refused"))
        self.assertEqual(cached.read_bytes(), refusing)

    def test_a_hook_holding_a_carriage_return_runs_under_autocrlf(self) -> None:
        """A blob whose bytes hold CRLF hashes to its own id only unfiltered;
        a filtered hash would refuse every run of that hook."""
        self.git(self.atlas, "config", "core.autocrlf", "true")
        hook = b"#!/usr/bin/env bash\n# written on Windows\r\necho refused >&2\nexit 3\n"
        self.publish({"pre-push": hook})
        shims = _lock_form.write_hook_shims(self.atlas)
        run = self.run_shim(shims)
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, err.decode().strip()), (3, "refused"))
        (cached,) = (shims / "blobs").iterdir()
        self.assertEqual(cached.read_bytes(), hook)

    def test_a_shim_held_open_is_replaced_once_the_reader_lets_go(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shim = _lock_form.write_hook_shims(self.atlas) / "pre-push"
        refusals = [PermissionError("in use")] * 3
        real_replace = os.replace

        def busy(source, target):
            if refusals:
                raise refusals.pop()
            real_replace(source, target)

        with patch.object(_lock_form, "HOOK_SHIM", _lock_form.HOOK_SHIM + "# reinstalled\n"), \
                patch.object(_lock_form, "SHIM_REPLACE_BACKOFF_SECONDS", 0), \
                patch.object(_lock_form.os, "replace", side_effect=busy):
            _lock_form.write_hook_shims(self.atlas)
        self.assertEqual(refusals, [])
        self.assertTrue(shim.read_bytes().endswith(b"# reinstalled\n"))

    def test_install_reports_what_it_left_and_fails_on_a_member_it_could_not_set(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        self.member("custom", "D:/elsewhere/hooks")
        self.member("locked")
        real_git = _lock_form.git_result

        def refusing(repo, *args, **kwargs):
            if args[-2:] == ("core.hooksPath", self.shim_dir().as_posix()) and repo.name == "locked":
                return _lock_form.GitProcessResult(args, 255, b"", b"error: could not lock config file")
            return real_git(repo, *args, **kwargs)

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), patch.object(_lock_form, "git_result", side_effect=refusing), \
                patch.object(_lock_form, "ROOT", self.atlas), \
                patch.object(_lock_form, "REPOS", self.repos), \
                patch.object(_lock_form, "registered_member_names", return_value=["custom", "locked"]):
            self.assertEqual(_lock_form.cmd_install_hooks(Namespace()), 1)
        self.assertEqual(
            stdout.getvalue().splitlines(),
            [
                "custom: core.hooksPath already set to D:/elsewhere/hooks; left alone",
                "locked: FAILED to set core.hooksPath: error: could not lock config file",
                "atlas: core.hooksPath -> owned-hook shims",
                "owned hook shims installed in 0 member(s), 1 left alone, 1 failed",
                "install-hooks: left on their own core.hooksPath: custom",
            ],
        )

    def test_install_with_no_owned_hooks_fails_without_touching_members(self) -> None:
        empty_tree = self.git(self.atlas, "hash-object", "-t", "tree", "--stdin", input="")
        commit = self.git(
            self.atlas, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", empty_tree, "-m", "none",
        )
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", commit)
        member = self.member("alpha")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), patch.object(_lock_form, "ROOT", self.atlas), \
                patch.object(_lock_form, "REPOS", self.repos), \
                patch.object(_lock_form, "registered_member_names", return_value=["alpha"]):
            self.assertEqual(_lock_form.cmd_install_hooks(Namespace()), 1)
        self.assertIn("install-hooks: shims not all written, members left unchanged", stdout.getvalue())
        self.assertEqual(
            subprocess.run(["git", "-C", str(member), "config", "--local", "--get", "core.hooksPath"]).returncode,
            1,
        )

    def test_a_shim_renamed_into_place_cannot_be_replaced_reports_rather_than_raising(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), patch.object(_lock_form, "ROOT", self.atlas), \
                patch.object(_lock_form, "SHIM_REPLACE_BACKOFF_SECONDS", 0), \
                patch.object(_lock_form.os, "replace", side_effect=PermissionError("in use")):
            self.assertEqual(_lock_form.cmd_install_hooks(Namespace()), 1)
        self.assertIn("shims not all written, members left unchanged: in use", stdout.getvalue())
        self.assertEqual([p.name for p in self.shim_dir().iterdir()], [])

    @unittest.skipIf(os.name == "nt", "Windows has no execute bit")
    def test_a_shim_that_lost_its_execute_bit_is_rewritten(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shim = _lock_form.write_hook_shims(self.atlas) / "pre-push"
        shim.chmod(0o644)
        _lock_form.write_hook_shims(self.atlas)
        self.assertTrue(shim.stat().st_mode & 0o100)

    def test_a_truncated_cached_hook_is_rewritten_before_it_runs(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        member = self.member("alpha")
        self.install(["alpha"])
        self.assertTrue(self.run_hook(member).startswith("owned "))
        (cached,) = (self.shim_dir() / "blobs").iterdir()
        cached.write_bytes(b"#!/usr/bin/env bash\necho truncated\n")
        self.assertTrue(self.run_hook(member).startswith("owned "))
        self.assertEqual(cached.read_bytes(), owned_hook("owned"))

    def run_shim(self, shims: Path, *, path: str | None = None, cwd: Path | None = None, **extra: str):
        environment = {**os.environ, **extra}
        if path is not None:
            environment["PATH"] = path + os.pathsep + environment["PATH"]
        run = subprocess.Popen(
            ["bash", str(shims / "pre-push"), "origin", "url"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=environment, cwd=None if cwd is None else str(cwd),
        )
        self.addCleanup(reap, run)
        return run

    def root_prepared_push(
        self,
        baseline_exit: int,
        candidate_exit: int,
        *,
        prepared_value: str | None = None,
        missing_tool: bool = False,
    ) -> dict:
        """Run a root push with different fetched and prepared debt tools."""
        run_id = getattr(self, "_root_prepared_runs", 0)
        self._root_prepared_runs = run_id + 1
        self.atlas = (
            Path(self._tmp.name).resolve()
            / f"atlas-root-{baseline_exit}-{candidate_exit}-{run_id}"
        )
        self.repos = self.atlas / "repos"
        subprocess.run(["git", "init", "-q", str(self.atlas)], check=True)
        self.member("alpha")
        self.git(self.atlas, "config", "--file", ".gitmodules",
                 "submodule.alpha.path", "repos/alpha")
        self.git(self.atlas, "config", "--file", ".gitmodules",
                 "submodule.alpha.url", "https://example.invalid/alpha")
        secret_probe = Path(self._tmp.name) / "secret-probe.json"
        debt_probe = Path(self._tmp.name) / "debt-probe.json"
        secret = (
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['ATLAS_SECRET_PROBE']).write_text("
            "json.dumps(sys.argv[1:]), encoding='utf-8')\n"
        ).encode()

        def conformance(label: str, exit_code: int) -> bytes:
            return (
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "ATLAS_STACK_ROOT = os.environ.get('ATLAS_STACK_ROOT')\n"
                "Path(os.environ['ATLAS_DEBT_PROBE']).write_text("
                f"json.dumps({{'label': {label!r}, 'args': sys.argv[1:], "
                "'stack': ATLAS_STACK_ROOT}), "
                "encoding='utf-8')\n"
                f"raise SystemExit({exit_code})\n"
            ).encode()
        scripts_root = Path(__file__).resolve().parent.parent
        owned = (scripts_root / "git-hooks" / "pre-push").read_bytes()
        self.publish(
            {"pre-push": owned},
            {
                "scripts/atlas-secret-scan.py": secret,
                "scripts/atlas-conformance.py": conformance("baseline", baseline_exit),
                "scripts/atlas_stack.py": b"ATLAS_STACK_ROOT = True\n",
                "scripts/atlas-build-identity.py": b"raise SystemExit(0)\n",
                "scripts/lockfile.py": b"raise SystemExit(0)\n",
                "scripts/process_tree.py": (scripts_root / "process_tree.py").read_bytes(),
                "scripts/windows_process.py": (scripts_root / "windows_process.py").read_bytes(),
                "scripts/darwin_process.py": (scripts_root / "darwin_process.py").read_bytes(),
            },
        )
        baseline = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main")
        scripts = self.atlas / "scripts"
        scripts.mkdir()
        (scripts / "atlas-conformance.py").write_bytes(
            conformance("candidate", candidate_exit)
        )
        (scripts / "atlas_stack.py").write_bytes(b"ATLAS_STACK_ROOT = True\n")
        if not missing_tool:
            (scripts / "atlas-build-identity.py").write_bytes(
                b"raise SystemExit(0)\n"
            )
        self.git(self.atlas, "add", ".gitmodules", "scripts")
        self.git(
            self.atlas, "-c", "user.name=t", "-c", "user.email=t@t",
            "commit", "-q", "-m", "root push",
        )
        pushed = self.git(self.atlas, "rev-parse", "HEAD")
        run = self.run_shim(
            _lock_form.write_hook_shims(self.atlas),
            cwd=self.atlas,
            ATLAS_SECRET_PROBE=str(secret_probe),
            ATLAS_DEBT_PROBE=str(debt_probe),
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="atlas.preparedTools",
            GIT_CONFIG_VALUE_0=(pushed if prepared_value is None else prepared_value),
            SKIP_LOCAL_GATE="1",
        )
        _, err = run.communicate(
            f"refs/heads/root {pushed} refs/heads/root {'0' * 40}\n".encode(),
            timeout=60,
        )
        return {
            "baseline": baseline,
            "debt": (
                json.loads(debt_probe.read_text(encoding="utf-8"))
                if debt_probe.is_file()
                else None
            ),
            "pushed": pushed,
            "returncode": run.returncode,
            "secret": (
                json.loads(secret_probe.read_text(encoding="utf-8"))
                if secret_probe.is_file()
                else None
            ),
            "text": err.decode(errors="replace"),
        }

    def test_a_push_from_the_stack_root_runs_secret_and_meta_debt_gates(self) -> None:
        """The prepared checker fails while the fetched checker would pass."""
        result = self.root_prepared_push(0, 19)
        text = result["text"]
        self.assertEqual(result["returncode"], 1, text)
        self.assertNotIn("no Atlas stack above this clone", text)
        self.assertNotIn("not a registered stack member", text)
        self.assertIn(result["pushed"], text)
        secret_args = result["secret"]
        self.assertEqual(secret_args[:2], ["check", "--root"])
        self.assertEqual(Path(secret_args[2]).resolve(), self.atlas)
        self.assertEqual(
            secret_args[3:],
            ["--rev", result["pushed"], "--allowlist-rev", result["baseline"]],
        )
        debt = result["debt"]
        self.assertEqual(debt["label"], "candidate")
        self.assertEqual(
            debt["args"],
            [
                "check", "--baseline-rev", result["baseline"],
                "--revision", result["pushed"],
            ],
        )
        self.assertEqual(Path(debt["stack"]).resolve(), self.atlas)
        self.assertIn("debt ratchet could not run (exit 19)", text)

    def test_a_prepared_fix_passes_when_the_fetched_checker_would_fail(self) -> None:
        """The candidate tool is the executable input; the baseline stays fetched."""
        result = self.root_prepared_push(19, 0)
        self.assertEqual(result["returncode"], 0, result["text"])
        self.assertEqual(result["debt"]["label"], "candidate")
        self.assertEqual(
            result["debt"]["args"],
            [
                "check", "--baseline-rev", result["baseline"],
                "--revision", result["pushed"],
            ],
        )
        self.assertIn(result["pushed"], result["text"])

    def test_invalid_prepared_tool_selections_fail_closed(self) -> None:
        cases = (
            ("", False, "full 40-character commit ID"),
            ("abc", False, "full 40-character commit ID"),
            ("f" * 40, False, "is unavailable in the Atlas object store"),
            (None, True, "lacks a required prepared tool"),
        )
        for prepared_value, missing_tool, message in cases:
            with self.subTest(prepared_value=prepared_value, missing_tool=missing_tool):
                result = self.root_prepared_push(
                    0,
                    0,
                    prepared_value=prepared_value,
                    missing_tool=missing_tool,
                )
                self.assertEqual(result["returncode"], 1, result["text"])
                self.assertIn(message, result["text"])
                self.assertIsNone(result["secret"])
                self.assertIsNone(result["debt"])

    def test_a_registered_submodule_with_a_registry_ascends_to_stack(self) -> None:
        """A member's own registry never captures the member as a stack.

        An actual submodule reports a superproject, so the locator must advance
        past it and run the owning stack's lock checker in finite time.
        """
        source = Path(self._tmp.name) / "member-source"
        subprocess.run(["git", "init", "-q", str(source)], check=True)
        (source / "Cargo.toml").write_text(
            '[package]\nname = "member"\nversion = "0.1.0"\n\n'
            '[dependencies]\nprovider = { git = '
            '"https://github.com/ryancinsight/provider", version = "0.1" }\n',
            encoding="utf-8",
            newline="\n",
        )
        (source / "Cargo.lock").write_text(
            '[[package]]\nname = "provider"\nversion = "0.1.0"\n'
            'source = "git+https://github.com/ryancinsight/provider.git?'
            'branch=main#abc123"\n',
            encoding="utf-8",
            newline="\n",
        )
        (source / ".gitmodules").write_text(
            '[submodule "nested"]\n\tpath = repos/nested\n\turl = ./nested\n',
            encoding="utf-8",
            newline="\n",
        )
        self.git(source, "add", "Cargo.toml", "Cargo.lock", ".gitmodules")
        self.git(
            source, "-c", "user.name=t", "-c", "user.email=t@t",
            "commit", "-q", "-m", "member",
        )
        owned = (Path(__file__).resolve().parent.parent.parent
                 / "scripts" / "git-hooks" / "pre-commit").read_bytes()
        files = {
            f"scripts/{name}": (SCRIPT.parent / name).read_bytes()
            for name in ("lockfile.py", "process_tree.py", "windows_process.py", "darwin_process.py")
        }
        self.publish({"pre-commit": owned}, files)
        self.git(
            self.atlas, "-c", "protocol.file.allow=always", "submodule", "add",
            "-q", str(source), "repos/alpha",
        )
        self.git(
            self.atlas, "-c", "user.name=t", "-c", "user.email=t@t",
            "commit", "-q", "-m", "register member",
        )
        member = self.repos / "alpha"
        (member / "Cargo.lock").write_text(
            '[[package]]\nname = "provider"\nversion = "0.1.0"\n',
            encoding="utf-8",
            newline="\n",
        )
        self.git(member, "add", "Cargo.lock")
        completed = subprocess.run(
            ["bash", str(Path(__file__).resolve().parent.parent.parent
                         / "scripts" / "git-hooks" / "pre-commit")],
            cwd=member,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertIn("LOCK FORM VIOLATION (staged)", completed.stderr)

    def test_a_tip_that_edits_the_root_hook_cannot_replace_its_gate(self) -> None:
        """The atlas root's `core.hooksPath=.githooks` runs the checked-out
        tip's own hook, and the trampoline prelude corrects only a copy that
        still contains the prelude (ATLAS-ROOT-HOOK-TIP-CONTROLLED). After
        install-hooks the root runs the shim, which executes the origin/main
        blob: a tip that rewrites `.githooks/pre-push` to allow everything
        still gates with main's refusing hook."""
        refusing = b"#!/usr/bin/env bash" + bytes([10]) + b"echo main-refused >&2" + bytes([10]) + b"exit 3" + bytes([10])
        self.publish({"pre-push": refusing})
        # The root sits on `.githooks`, whose pre-push a pushed tip controls.
        self.git(self.atlas, "config", "core.hooksPath", ".githooks")
        root_hooks = self.atlas / ".githooks"
        root_hooks.mkdir(parents=True, exist_ok=True)
        allowing = b"#!/usr/bin/env bash" + bytes([10]) + b"echo tip-allowed >&2" + bytes([10]) + b"exit 0" + bytes([10])
        (root_hooks / "pre-push").write_bytes(allowing)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout),                 patch.object(_lock_form, "ROOT", self.atlas),                 patch.object(_lock_form, "REPOS", self.repos),                 patch.object(_lock_form, "registered_member_names", return_value=()):
            self.assertEqual(_lock_form.cmd_install_hooks(Namespace()), 0)
        self.assertIn("atlas: core.hooksPath -> owned-hook shims", stdout.getvalue())
        hooks_path = self.git(self.atlas, "config", "--get", "core.hooksPath")
        shims = _lock_form.write_hook_shims(self.atlas)
        self.assertEqual(os.path.normcase(os.path.realpath(hooks_path)),
                         os.path.normcase(os.path.realpath(str(shims))))
        run = self.run_shim(Path(hooks_path))
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, err.decode().strip()), (3, "main-refused"))

    def test_a_refusing_hook_refuses_through_its_shim(self) -> None:
        self.publish({"pre-push": b"#!/usr/bin/env bash\necho refused >&2\nexit 3\n"})
        shims = _lock_form.write_hook_shims(self.atlas)
        run = self.run_shim(shims)
        _, err = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, err.decode().strip()), (3, "refused"))

    def _assert_concurrent_cache_publication(self, initial_cache: bytes | None = None) -> None:
        """A stalled writer cannot expose partial bytes or replace a winner."""
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        if initial_cache is not None:
            blob = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main:scripts/git-hooks/pre-push")
            blob_path = shims / "blobs" / blob
            blob_path.parent.mkdir(parents=True, exist_ok=True)
            blob_path.write_bytes(initial_cache)
        fake = Path(self._tmp.name) / "fake-bin"
        fake.mkdir()
        server = self.enterContext(socket.socket())
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(60)
        endpoint = server.getsockname()
        real = shutil.which("git")
        probe = fake / "git_probe.py"
        probe.write_text(
            "import socket, subprocess, sys\n"
            "result = subprocess.run(sys.argv[1:], capture_output=True, timeout=60)\n"
            "sys.stderr.buffer.write(result.stderr)\n"
            "if 'cat-file' in sys.argv[2:] and result.returncode == 0:\n"
            "    sys.stdout.buffer.write(result.stdout[:40]); sys.stdout.buffer.flush()\n"
            f"    with socket.create_connection({endpoint!r}, timeout=60) as signal:\n"
            "        signal.sendall(b'ready')\n"
            "        if signal.recv(1) != b'g': raise RuntimeError('publication release closed')\n"
            "    sys.stdout.buffer.write(result.stdout[40:])\n"
            "else:\n"
            "    sys.stdout.buffer.write(result.stdout)\n"
            "raise SystemExit(result.returncode)\n",
            encoding="utf-8",
        )
        (fake / "git").write_text(
            "#!/usr/bin/env bash\nexec " + _lock_form._shell_word(sys.executable)
            + " -I " + _lock_form._shell_word(probe.as_posix()) + " "
            + _lock_form._shell_word(Path(real).as_posix()) + ' "$@"\n',
            encoding="utf-8",
        )
        (fake / "git").chmod(0o755)
        first = self.run_shim(shims, path=fake.as_posix())
        connection, _ = server.accept()
        signal = self.enterContext(connection)
        signal.settimeout(60)
        reader = self.enterContext(signal.makefile("rb"))
        self.assertEqual(reader.read(5), b"ready")
        blob = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main:scripts/git-hooks/pre-push")
        blob_dir = shims / "blobs"
        # Ready is sent after the prefix reaches the private partial file.
        partial = next(path for path in blob_dir.iterdir() if path.name.startswith(f"{blob}."))
        self.assertEqual(partial.read_bytes(), owned_hook("owned")[:40])
        second = self.run_shim(shims)
        out, err = second.communicate(b"line\n", timeout=60)
        self.assertEqual((second.returncode, out.decode().strip()),
                         (0, "owned argc=2 [origin] [url] <line>"), err.decode())
        winner = blob_dir / blob
        winner_inode = winner.stat().st_ino
        signal.sendall(b"g")
        out, err = first.communicate(b"line\n", timeout=60)
        self.assertEqual((first.returncode, out.decode().strip()),
                         (0, "owned argc=2 [origin] [url] <line>"), err.decode())
        (cached,) = blob_dir.iterdir()
        self.assertEqual(cached.read_bytes(), owned_hook("owned"))
        # The completed publication remains the same file when the first
        # writer resumes; checking bytes alone would miss a replacement.
        self.assertEqual([path.name for path in blob_dir.iterdir()], [blob])
        self.assertEqual((blob_dir / blob).stat().st_ino, winner_inode)

    def test_a_cache_being_written_is_never_visible_or_run(self) -> None:
        self._assert_concurrent_cache_publication()

    def test_a_corrupt_cache_is_repaired_by_the_concurrent_publisher(self) -> None:
        self._assert_concurrent_cache_publication(b"corrupt cache")

    def test_cache_lookup_ignores_shell_startup_output(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        startup = Path(self._tmp.name) / "shell-startup"
        startup.write_text('printf "startup:%s\\n" "${BASH_SOURCE[0]}"\n', encoding="utf-8")
        run = self.run_shim(shims, BASH_ENV=str(startup))
        out, err = run.communicate(b"line\n", timeout=60)
        self.assertEqual(run.returncode, 0, err.decode())
        self.assertIn("owned argc=2 [origin] [url] <line>", out.decode())

    def test_cache_worker_ignores_python_startup_hooks(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        untrusted = Path(self._tmp.name) / "python-path"
        untrusted.mkdir()
        marker = untrusted / "marker"
        (untrusted / "sitecustomize.py").write_text(
            "from pathlib import Path\n"
            f"Path({str(marker)!r}).write_text('startup hook executed')\n", encoding="utf-8",
        )
        environment = {**os.environ, "PYTHONPATH": str(untrusted)}
        subprocess.run([sys.executable, "-c", "pass"], env=environment, check=True, timeout=60)
        self.assertEqual(marker.read_text(), "startup hook executed")
        marker.write_text("untouched")
        run = self.run_shim(shims, PYTHONPATH=str(untrusted))
        out, err = run.communicate(b"line\n", timeout=60)
        self.assertEqual((run.returncode, out.decode().strip()),
                         (0, "owned argc=2 [origin] [url] <line>"), err.decode())
        self.assertEqual(marker.read_text(), "untouched")

    def test_a_failed_write_runs_nothing_and_leaves_no_partial(self) -> None:
        """origin/main names a hook blob the object store lacks, and the cache
        holds a corrupt copy: the shim refuses without running either."""
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        missing = "1" * 40

        def mktree(entry: str) -> str:
            # Bytes, so Windows text mode does not end each name in a CR.
            return subprocess.run(
                ["git", "-C", str(self.atlas), "mktree", "--missing"],
                input=entry.encode(), capture_output=True, check=True,
            ).stdout.decode().strip()

        hooks = mktree(f"100755 blob {missing}\tpre-push\n")
        scripts = mktree(f"040000 tree {hooks}\tgit-hooks\n")
        top = mktree(f"040000 tree {scripts}\tscripts\n")
        commit = self.git(
            self.atlas, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", top, "-p", self.git(self.atlas, "rev-parse", "refs/remotes/origin/main"),
            "-m", "gone",
        )
        self.git(self.atlas, "update-ref", "refs/remotes/origin/main", commit)
        corrupt = shims / "blobs" / missing
        corrupt.parent.mkdir()
        corrupt.write_bytes(b"#!/usr/bin/env bash\necho CORRUPT-CACHE-RAN\n")
        run = self.run_shim(shims)
        out, error = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, out.decode()), (1, ""))
        self.assertIn("git cat-file", error.decode())
        self.assertNotIn("process-owner floor", error.decode())
        self.assertEqual(sorted(p.name for p in (shims / "blobs").iterdir()), [missing])

    def test_an_unexpected_cache_directory_is_preserved_and_refused(self) -> None:
        """A cache key owned by a directory is not removable cache corruption."""
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        blob = self.git(self.atlas, "rev-parse", "refs/remotes/origin/main:scripts/git-hooks/pre-push")
        cache_dir = shims / "blobs" / blob
        cache_dir.mkdir(parents=True)
        marker = cache_dir / "user-data"
        marker.write_bytes(b"preserve")

        run = self.run_shim(shims)
        out, _ = run.communicate(b"", timeout=60)
        self.assertEqual((run.returncode, out.decode()), (1, ""))
        self.assertTrue(cache_dir.is_dir())
        self.assertEqual(marker.read_bytes(), b"preserve")
        self.assertEqual([path.name for path in (shims / "blobs").iterdir()], [blob])

    def test_an_exported_common_dir_does_not_redirect_the_lookup(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        member = self.member("alpha")
        run = self.run_shim(
            shims, GIT_COMMON_DIR=str(member / ".git"), GIT_OBJECT_DIRECTORY=str(member / ".git" / "objects"),
        )
        out, err = run.communicate(b"line\n", timeout=60)
        self.assertEqual((run.returncode, out.decode().strip()),
                         (0, "owned argc=2 [origin] [url] <line>"), err.decode())

    def test_a_reinstall_never_exposes_a_partial_shim(self) -> None:
        """Rewriting the shims while a refusing hook runs must never let a run pass."""
        self.publish({"pre-push": b"#!/usr/bin/env bash\nexit 3\n"})
        shims = _lock_form.write_hook_shims(self.atlas)
        shim = shims / "pre-push"
        content = shim.read_bytes()
        with patch.object(_lock_form, "HOOK_SHIM", _lock_form.HOOK_SHIM + "# reinstalled\n"):
            replaced = []
            real_replace = os.replace

            def observe(source, target):
                # The target still holds the whole previous shim when the
                # rename happens: nothing truncated it first.
                replaced.append(Path(target).read_bytes())
                real_replace(source, target)

            with patch.object(_lock_form.os, "replace", side_effect=observe):
                _lock_form.write_hook_shims(self.atlas)
            self.assertEqual(replaced, [content])
            self.assertTrue(shim.read_bytes().endswith(b"# reinstalled\n"))
            # A second install with unchanged bytes writes nothing.
            with patch.object(_lock_form.os, "replace", side_effect=AssertionError("rewrote")):
                _lock_form.write_hook_shims(self.atlas)
        self.assertEqual([p.name for p in shims.iterdir() if p.name.startswith(".")], [])

    def test_install_without_origin_main_says_to_fetch(self) -> None:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            with patch.object(_lock_form, "ROOT", self.atlas):
                self.assertEqual(_lock_form.cmd_install_hooks(Namespace()), 1)
        self.assertIn("fetch it first", stdout.getvalue())

    def test_a_missing_owned_hook_refuses_rather_than_passing(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        shims = _lock_form.write_hook_shims(self.atlas)
        self.publish({"pre-commit": b"#!/usr/bin/env bash\n"})
        result = subprocess.run(["bash", str(shims / "pre-push")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("has no scripts/git-hooks/pre-push", result.stderr)

    def test_a_linked_atlas_tree_writes_into_the_common_git_directory(self) -> None:
        self.publish({"pre-push": owned_hook("owned")})
        self.git(self.atlas, "-c", "user.name=t", "-c", "user.email=t@t",
                 "commit", "-q", "--allow-empty", "-m", "base")
        linked = Path(self._tmp.name) / "linked"
        self.git(self.atlas, "worktree", "add", "-q", "--detach", str(linked))
        self.assertEqual(_lock_form.write_hook_shims(linked), self.shim_dir())

    def test_concurrent_first_runs_each_execute_the_whole_hook(self) -> None:
        # Large enough that a cache written in place is caught part-written.
        padding = b"".join(b"# %06d padding\n" % line for line in range(20000))
        hook = owned_hook("owned") + padding
        self.publish({"pre-push": hook})
        shims = _lock_form.write_hook_shims(self.atlas)
        runs = [self.run_shim(shims) for _ in range(24)]
        outcomes = [run.communicate(b"line\n", timeout=120) for run in runs]
        self.assertEqual(
            [(run.returncode, out.decode().strip()) for run, (out, _) in zip(runs, outcomes)],
            [(0, "owned argc=2 [origin] [url] <line>")] * len(runs),
            [err.decode() for _, err in outcomes],
        )
        (cached,) = (shims / "blobs").iterdir()
        self.assertEqual(cached.read_bytes(), hook)


STALLED_TREE = textwrap.dedent(
    """\
    import os, subprocess, sys, time

    beat = os.environ["FAKE_HEARTBEAT"]
    if sys.argv[1:2] == ["--child"]:
        # Holds the pipes the parent was given, beating until told to stop or
        # for 80 s, so a test that fails to end it cannot leave it behind.
        for count in range(400):
            if os.path.exists(beat + ".stop"):
                break
            with open(beat, "w") as handle:
                handle.write(str(count))
            time.sleep(0.2)
        sys.exit(0)
    subprocess.Popen([sys.executable, __file__, "--child"])
    time.sleep(80)
    """
)

# The tree is ended by a kill and a drain of the pipes it held, which the
# runner bounds at a few seconds each; the margin also absorbs host load. The
# child outlives any deadline plus this margin, so a call that waited for it
# would exceed it.
TEARDOWN_MARGIN_SECONDS = 20
STALL_DEADLINE_SECONDS = 5

class PublishRequestTests(unittest.TestCase):
    """One member, one hook request, and a re-run that reuses it."""

    def test_publish_hooks_takes_no_branch_of_its_own(self) -> None:
        """A 14:47 run named `ci/sync-stack-hooks-20260921` and a 16:03 run the
        default, leaving thirteen members two open requests that deployed
        different hook revisions -- and a date marker on a ref."""
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("--branch", source)
        self.assertIn("branch = PUBLISH_BRANCH", source)

    def test_an_open_request_is_the_idempotent_case(self) -> None:
        """A re-run force-pushes the same branch, so `gh pr create` refuses; the
        request it names already points at the commit just pushed. Raising there
        skipped the `--auto` enqueue for exactly the members that needed it."""
        self.assertTrue(_lock_form.request_already_open(
            1, 'a pull request for branch "ci/sync-stack-hooks" already exists:\n'))

    def test_any_other_refusal_still_fails(self) -> None:
        self.assertFalse(
            _lock_form.request_already_open(1, "could not resolve to a Repository"))

    def test_a_created_request_is_not_mistaken_for_an_existing_one(self) -> None:
        self.assertFalse(_lock_form.request_already_open(0, ""))


if __name__ == "__main__":
    unittest.main()


class LockUnitsTestCase(unittest.TestCase):
    """`status` and `restore` act on every tracked lock at HEAD, members and
    superproject alike."""

    MANIFEST = textwrap.dedent(
        """\
        [package]
        name = "member"
        version = "0.1.0"

        [dependencies]
        eunomia = { version = "0.8", git = "https://github.com/ryancinsight/eunomia" }
        """
    )

    def _git(self, repo: Path, *args: str) -> None:
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
            check=True,
            capture_output=True,
        )

    def _commit(self, repo: Path, files: dict[str, str]) -> None:
        repo.mkdir(parents=True, exist_ok=True)
        self._git(repo, "init", "-q", "-b", "main")
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        self._git(repo, "add", "-A")
        self._git(repo, "commit", "-q", "-m", "seed")

    @contextlib.contextmanager
    def _stack(self, member_lock: str, tool_lock: str):
        with tempfile.TemporaryDirectory(prefix="atlas-lock-units-") as temp:
            root = Path(temp)
            self._commit(root / "repos" / "synthetic", {"Cargo.toml": self.MANIFEST, "Cargo.lock": member_lock})
            self._commit(
                root,
                {"tools/t/Cargo.toml": self.MANIFEST, "tools/t/Cargo.lock": tool_lock},
            )
            with (
                patch.object(_lock_form, "REPOS", root / "repos"),
                patch.object(_lock_form, "ROOT", root),
                patch.object(_lock_form, "registered_member_names", lambda: {"synthetic"}),
            ):
                yield root

    def test_every_tracked_lock_of_the_members_and_the_superproject_is_a_unit(self) -> None:
        with self._stack(STANDALONE, STRIPPED):
            units = _lock_form.lock_units()
        self.assertEqual(
            [(unit.label, unit.lock) for unit in units],
            [("synthetic", "Cargo.lock"), ("atlas", "tools/t/Cargo.lock")],
        )
        self.assertEqual(units[0].committed, STANDALONE)
        self.assertEqual(units[0].facts.git_dependencies, {"eunomia"})
        self.assertEqual(units[1].facts.local, {"member"})

    def test_restore_reverts_a_lock_only_the_overlay_rewrote(self) -> None:
        with self._stack(STANDALONE, STANDALONE) as root:
            lock = root / "repos" / "synthetic" / "Cargo.lock"
            lock.write_text(STRIPPED, encoding="utf-8", newline="\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                _lock_form.cmd_restore(None)
            self.assertEqual(lock.read_text(encoding="utf-8"), STANDALONE)
        self.assertIn("restored overlay churn: synthetic/Cargo.lock", output.getvalue())

    def test_restore_leaves_a_real_change_alone(self) -> None:
        repinned = STANDALONE.replace("#abc123", "#feedface")
        with self._stack(STANDALONE, STANDALONE) as root:
            lock = root / "repos" / "synthetic" / "Cargo.lock"
            lock.write_text(repinned, encoding="utf-8", newline="\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                _lock_form.cmd_restore(None)
            self.assertEqual(lock.read_text(encoding="utf-8"), repinned)
        self.assertIn("kept: synthetic/Cargo.lock (real change, left alone)", output.getvalue())

    def test_restore_leaves_a_working_copy_alone_when_the_committed_lock_violates(self) -> None:
        """The working copy may be the repair, and reverting it would restore the
        defect; `lockfile.py --regenerate` is the route for such a lock."""
        with self._stack(STRIPPED, STANDALONE) as root:
            lock = root / "repos" / "synthetic" / "Cargo.lock"
            lock.write_text(STANDALONE, encoding="utf-8", newline="\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                _lock_form.cmd_restore(None)
            self.assertEqual(lock.read_text(encoding="utf-8"), STANDALONE)
        self.assertIn("committed lock itself violates", output.getvalue())

    def test_a_unit_is_the_committed_lock_not_the_staged_one(self) -> None:
        with self._stack(STANDALONE, STANDALONE) as root:
            member = root / "repos" / "synthetic"
            (member / "Cargo.lock").write_text(STRIPPED, encoding="utf-8", newline="\n")
            self._git(member, "add", "Cargo.lock")
            units = _lock_form.lock_units()
        self.assertEqual(units[0].committed, STANDALONE)

    def test_status_reports_the_committed_and_working_verdicts(self) -> None:
        with self._stack(STANDALONE, STRIPPED) as root:
            (root / "repos" / "synthetic" / "Cargo.lock").write_text(STRIPPED, encoding="utf-8", newline="\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                _lock_form.cmd_status(None)
        rows = {line.split()[0]: line.split()[1:] for line in output.getvalue().splitlines()[1:]}
        self.assertEqual(rows["synthetic/Cargo.lock"], ["ok", "STRIPPED"])
        self.assertEqual(rows["atlas/tools/t/Cargo.lock"], ["STRIPPED", "STRIPPED"])


# The tree is ended by a kill and a drain of the pipes it held, which the
# runner bounds at a few seconds each; the margin also absorbs host load. The
# child outlives any deadline plus this margin, so a call that waited for it
# would exceed it.
TEARDOWN_MARGIN_SECONDS = 20
STALL_DEADLINE_SECONDS = 5


STALLED_TREE = textwrap.dedent(
    """\
    import os, subprocess, sys, time

    beat = os.environ["FAKE_HEARTBEAT"]
    if sys.argv[1:2] == ["--child"]:
        # Holds the pipes the parent was given, beating until told to stop or
        # for 80 s, so a test that fails to end it cannot leave it behind.
        for count in range(400):
            if os.path.exists(beat + ".stop"):
                break
            with open(beat, "w") as handle:
                handle.write(str(count))
            time.sleep(0.2)
        sys.exit(0)
    subprocess.Popen([sys.executable, __file__, "--child"])
    time.sleep(80)
    """
)

# The tree is ended by a kill and a drain of the pipes it held, which the
# runner bounds at a few seconds each; the margin also absorbs host load. The
# child outlives any deadline plus this margin, so a call that waited for it
# would exceed it.
TEARDOWN_MARGIN_SECONDS = 20
STALL_DEADLINE_SECONDS = 5


class TreeDeadlineTestCase(unittest.TestCase):
    """A command that outlives its deadline is ended together with its child.

    A parent killed alone leaves a descendant holding the output pipes, and
    reading them then blocks until the descendant exits."""

    def _assert_tree_ended(self, call) -> object:
        with tempfile.TemporaryDirectory(prefix="atlas-tree-") as tmp:
            script = Path(tmp) / "stalled_tree.py"
            script.write_text(STALLED_TREE, encoding="utf-8")
            beat = Path(tmp) / "beat"
            try:
                with patch.dict(os.environ, {"FAKE_HEARTBEAT": str(beat)}):
                    started = time.monotonic()
                    outcome = call(script)
                    elapsed = time.monotonic() - started
                self.assertLess(elapsed, STALL_DEADLINE_SECONDS + TEARDOWN_MARGIN_SECONDS)
                self.assertTrue(beat.exists(), "the child never started")
                first = int(beat.read_text(encoding="utf-8") or "0")
                time.sleep(1.0)
                # Five beats would have passed had the child survived.
                self.assertEqual(int(beat.read_text(encoding="utf-8") or "0"), first)
            finally:
                Path(str(beat) + ".stop").write_text("stop", encoding="utf-8")
            return outcome

    def test_a_command_whose_child_outlives_the_deadline_is_ended_with_its_tree(self) -> None:
        def call(script: Path) -> None:
            with patch.object(_lock_form, "GIT_DEADLINE_SECONDS", STALL_DEADLINE_SECONDS):
                with self.assertRaisesRegex(RuntimeError, "timed out"):
                    _lock_form.run(sys.executable, str(script))

        self._assert_tree_ended(call)
