#!/usr/bin/env python3
"""Tests for the gitlink pin-drift guard.

Every case builds throwaway repositories in a tempdir -- a "published" member
repository, a meta repository recording a gitlink for it, and a member clone --
and drives the guard through its `main`. What the guard measures is a relation
between three repositories, so a mocked `git` would assert the mock rather than
the behaviour; the local paths stand in for remote URLs, which is exactly what
`ls-remote` reads.

The cases that matter most are the ones that must not pass: a pin ahead of the
default branch, and an unreachable remote. Either one silently reported as
clean would defeat the guard, so both assert the exit status *and* the member
named in the report.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "atlas-pin-drift.py"
SPEC = importlib.util.spec_from_file_location("atlas_pin_drift", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
guard = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = guard
SPEC.loader.exec_module(guard)

IDENT = ("-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false")
MEMBER = "demo"


class PinDriftTestCase(unittest.TestCase):
    """A published member, a meta repository pinning it, and a member clone."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="atlas-pin-drift-")
        self.root = Path(self._tmp.name)
        self.environment = os.environ.copy()
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            self.environment.pop(key, None)
        # A private global config, so the developer's own aliases and
        # `init.defaultBranch` cannot change what these repositories do.
        self.environment["GIT_CONFIG_GLOBAL"] = str(self.root / "gitconfig")
        self.environment["GIT_CONFIG_NOSYSTEM"] = "1"
        (self.root / "gitconfig").write_text("", encoding="utf-8")
        self._env = mock.patch.dict(os.environ, self.environment, clear=True)
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)

        self.waivers = self.root / "waivers.json"
        self.meta = self.root / "meta"
        self.published = self.root / "published"

    # -- fixture construction -------------------------------------------------

    def git(self, repo: Path, *args: str) -> str:
        proc = subprocess.run(
            ["git", "-C", str(repo), *IDENT, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=self.environment,
        )
        self.assertEqual(proc.returncode, 0, f"git {args}: {proc.stderr}")
        return proc.stdout.strip()

    def publish(self, commits: int = 2, branch: str = "main") -> None:
        """Create the member repository the guard will read as a remote."""
        self.published.mkdir()
        self.git(self.published, "init", "-b", branch, "--quiet")
        for index in range(commits):
            self.commit_to(self.published, index)

    def commit_to(self, repo: Path, index: int) -> str:
        (repo / "file.txt").write_text(f"revision {index}\n", encoding="utf-8")
        self.git(repo, "add", "file.txt")
        self.git(repo, "commit", "--quiet", "-m", f"commit {index}")
        return self.git(repo, "rev-parse", "HEAD")

    def clone_member(self, *, shallow: bool = False) -> Path:
        clone = self.meta / "repos" / MEMBER
        clone.parent.mkdir(parents=True, exist_ok=True)
        source = self.published.as_uri() if shallow else self.published.as_posix()
        depth = ["--depth", "1"] if shallow else []
        proc = subprocess.run(
            ["git", "clone", "--quiet", *depth, source, str(clone)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=self.environment,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return clone

    def build_meta(self, url: str | None = None) -> None:
        """Create the meta repository whose `.gitmodules` registers the member."""
        self.meta.mkdir(exist_ok=True)
        self.git(self.meta, "init", "-b", "main", "--quiet")
        (self.meta / ".gitmodules").write_text(
            f'[submodule "repos/{MEMBER}"]\n'
            f"\tpath = repos/{MEMBER}\n"
            f"\turl = {self.published.as_posix() if url is None else url}\n",
            encoding="utf-8",
        )
        self.git(self.meta, "add", ".gitmodules")
        self.git(self.meta, "commit", "--quiet", "-m", "register member")

    def pin(self, sha: str) -> None:
        """Record `sha` as the member's gitlink in a new meta commit."""
        self.git(
            self.meta, "update-index", "--add", "--cacheinfo", f"160000,{sha},repos/{MEMBER}"
        )
        self.git(self.meta, "commit", "--quiet", "-m", f"pin {sha[:10]}")

    def write_waivers(self, entries: list[dict]) -> None:
        import json

        self.waivers.write_text(json.dumps({"waivers": entries}), encoding="utf-8")

    # -- driving the guard ----------------------------------------------------

    def run_guard(self, *extra: str) -> tuple[int, str]:
        argv = [
            "--repo", str(self.meta),
            "--waivers", str(self.waivers),
            "--timeout", "120",
            *extra,
        ]
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            status = guard.main(argv)
        return status, stream.getvalue()

    # -- cases ----------------------------------------------------------------

    def test_pin_at_the_default_tip_is_clean(self) -> None:
        self.publish(commits=2)
        tip = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        self.pin(tip)
        status, output = self.run_guard()
        self.assertEqual(status, 0, output)
        # The tip, not the `ref: refs/heads/...` line `ls-remote --symref`
        # answers with first: reading that as the tip printed `@ ref: refs/`
        # for every member and would have hidden a wrong tip behind a right count.
        self.assertIn(f"ok: {MEMBER} -- 0 behind main @ {tip[:10]}", output)
        self.assertIn("atlas-pin-drift: OK - 1 member(s) within 1", output)

    def test_registered_member_without_a_pin_or_url_is_unavailable(self) -> None:
        self.publish()
        self.build_meta()
        status, output = self.run_guard()
        self.assertEqual(status, 2, output)
        self.assertIn("no committed gitlink for repos/demo", output)

        self.pin(self.git(self.published, "rev-parse", "HEAD"))
        (self.meta / ".gitmodules").write_text(
            '[submodule "demo"]\n\tpath = repos/demo\n', encoding="utf-8"
        )
        self.git(self.meta, "add", ".gitmodules")
        self.git(self.meta, "commit", "-m", "remove remote URL")
        status, output = self.run_guard()
        self.assertEqual(status, 2, output)
        self.assertIn("no registered URL for repos/demo", output)
        status, output = self.run_guard("--member", "unknown", "--json")
        self.assertEqual(status, 2, output)
        self.assertIn("unknown registered members: unknown", json.loads(output)["diagnostics"][0])

    def test_shallow_history_reports_only_equal_pins_as_measured(self) -> None:
        self.publish()
        tip = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member(shallow=True)
        self.pin(tip)
        status, output = self.run_guard()
        self.assertEqual(status, 0, output)
        self.pin(self.git(self.published, "rev-parse", "HEAD^"))
        status, output = self.run_guard()
        self.assertEqual(status, 2, output)
        self.assertIn("with shallow history", output)

    def test_branch_moving_during_fetch_keeps_the_advertised_commit(self) -> None:
        self.publish()
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        clone = self.clone_member()
        self.pin(pinned)
        advertised = self.commit_to(self.published, 2)
        tree = self.git(self.published, "rev-parse", f"{advertised}^{{tree}}")
        publish_default = guard.published_default

        def move_after_observation(*args):
            observed = publish_default(*args)
            self.commit_to(self.published, 3)
            return observed

        with mock.patch.object(guard, "published_default", side_effect=move_after_observation):
            status, output = self.run_guard("--json")
        self.assertEqual(status, 0, output)
        data = json.loads(output)
        self.assertEqual(data["atlas_revision"], self.git(self.meta, "rev-parse", "HEAD"))
        (reading,) = data["readings"]
        self.assertEqual((reading["tip"], reading["tip_tree"], reading["behind"]),
                         (advertised, tree, 1))
        self.assertEqual(self.git(clone, "rev-parse", "origin/main"), pinned)
        self.assertFalse((clone / ".git" / "FETCH_HEAD").exists())

        with mock.patch.object(guard, "_git", wraps=guard._git) as probes:
            status, output = self.run_guard("--max-behind", "2")
        self.assertEqual(status, 0, output)
        self.assertFalse(any(call.args[1] == "fetch" for call in probes.call_args_list))

    def test_rewritten_remote_tip_is_unavailable_after_fetch(self) -> None:
        self.publish()
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        self.pin(pinned)
        advertised = self.commit_to(self.published, 2)
        publish_default = guard.published_default

        def rewrite_after_observation(*args):
            observed = publish_default(*args)
            self.git(self.published, "reset", "--hard", pinned)
            self.commit_to(self.published, 3)
            return observed

        with mock.patch.object(guard, "published_default", side_effect=rewrite_after_observation):
            status, output = self.run_guard("--json")
        self.assertEqual(status, 2, output)
        (reading,) = json.loads(output)["readings"]
        self.assertEqual(reading["tip"], advertised)
        self.assertIn("unavailable after fetch", reading["unavailable"])
        self.assertIsNone(reading["behind"])

    def test_one_commit_behind_is_within_the_sweep_allowance(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        tip_tree = self.git(self.published, "rev-parse", "HEAD^{tree}")
        self.build_meta()
        self.clone_member()
        self.commit_to(self.published, 2)
        self.pin(pinned)
        status, output = self.run_guard()
        self.assertEqual(status, 0, output)
        self.assertIn(f"ok: {MEMBER} -- 1 behind main", output)
        self.assertNotIn("PIN DRIFT", output)

    def test_behind_past_the_threshold_fails_and_names_the_member(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        for index in range(2, 5):
            self.commit_to(self.published, index)
        self.pin(pinned)
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn(f"PIN DRIFT: {MEMBER} -- 3 commit(s) behind main", output)
        self.assertIn("atlas-pin-drift: FAIL - 1 member(s) drifted or off-default", output)

    def test_threshold_is_configurable(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        for index in range(2, 5):
            self.commit_to(self.published, index)
        self.pin(pinned)
        status, output = self.run_guard("--max-behind", "3")
        self.assertEqual(status, 0, output)
        self.assertIn(f"ok: {MEMBER} -- 3 behind main", output)

    def test_pin_ahead_of_the_default_is_reported_as_off_default(self) -> None:
        """A pin naming a commit the member never published is its own failure."""
        self.publish(commits=2)
        self.build_meta()
        clone = self.clone_member()
        unpublished = self.commit_to(clone, 99)
        self.pin(unpublished)
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn(f"OFF-DEFAULT: {MEMBER}", output)
        self.assertIn("1 commit(s) of the pin are absent from the default branch", output)
        self.assertNotIn("PIN DRIFT", output)

    def test_waiver_does_not_excuse_an_off_default_pin(self) -> None:
        self.publish(commits=2)
        self.build_meta()
        clone = self.clone_member()
        unpublished = self.commit_to(clone, 99)
        self.pin(unpublished)
        self.write_waivers(
            [{"member": MEMBER, "reason": "held deliberately", "reopen": "never"}]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn(f"OFF-DEFAULT: {MEMBER}", output)
        self.assertNotIn("waived:", output)

    def test_waiver_explains_drift(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        for index in range(2, 6):
            self.commit_to(self.published, index)
        self.pin(pinned)
        self.write_waivers(
            [
                {
                    "member": MEMBER,
                    "reason": "ATLAS-EXAMPLE-1: advancing re-imports a ratchet regression",
                    "reopen": "member PR #7 merges",
                }
            ]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 0, output)
        self.assertIn(f"waived: {MEMBER} -- 4 behind main", output)
        self.assertIn("re-open: member PR #7 merges", output)
        self.assertIn("atlas-pin-drift: OK - 0 member(s) within 1", output)
        self.assertIn("1 waived", output)

    def test_bounded_waiver_waits_until_the_pin_exceeds_normal_lag(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        self.commit_to(self.published, 2)
        self.pin(pinned)
        current_tree = self.git(self.published, "rev-parse", "HEAD^{tree}")
        wrong = "0" * 40
        for recorded_pin, recorded_tree in ((wrong, current_tree), (pinned, wrong)):
            with self.subTest(gitlink=recorded_pin, tip_tree=recorded_tree):
                self.write_waivers(
                    [{"member": MEMBER, "reason": "reviewed docs lag", "reopen": "#111 lands",
                      "gitlink": recorded_pin, "tip_tree": recorded_tree, "max_commits": 2}]
                )
                status, output = self.run_guard()
                self.assertEqual(status, 0, output)
                self.assertIn("ok: demo -- 1 behind", output)

    def test_bounded_waiver_requires_the_recorded_gitlink_and_limit(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        for index in range(2, 4):
            self.commit_to(self.published, index)
        tip_tree = self.git(self.published, "rev-parse", "HEAD^{tree}")
        self.pin(pinned)
        self.write_waivers(
            [{"member": MEMBER, "reason": "reviewed docs lag", "reopen": "#111 lands",
              "gitlink": pinned, "tip_tree": tip_tree, "max_commits": 2}]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 0, output)
        self.assertIn("waived: demo -- 2 behind", output)

    def test_bounded_waiver_fails_above_its_limit(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        tip_tree = self.git(self.published, "rev-parse", "HEAD^{tree}")
        self.build_meta()
        self.clone_member()
        for index in range(2, 5):
            self.commit_to(self.published, index)
        tip_tree = self.git(self.published, "rev-parse", "HEAD^{tree}")
        self.pin(pinned)
        self.write_waivers(
            [{"member": MEMBER, "reason": "reviewed docs lag", "reopen": "#111 lands",
              "gitlink": pinned, "tip_tree": tip_tree, "max_commits": 2}]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn("WAIVER EXPIRED: demo", output)

    def test_bounded_waiver_fails_for_a_different_gitlink(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        tip_tree = self.git(self.published, "rev-parse", "HEAD^{tree}")
        self.build_meta()
        self.clone_member()
        for index in range(2, 4):
            self.commit_to(self.published, index)
        self.pin(pinned)
        wrong = "0" * 40
        self.write_waivers(
            [{"member": MEMBER, "reason": "reviewed docs lag", "reopen": "#111 lands",
              "gitlink": wrong, "tip_tree": tip_tree, "max_commits": 2}]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn("WAIVER MISMATCH: demo", output)

    def test_bounded_waiver_fails_for_a_different_tip_tree(self) -> None:
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        for index in range(2, 4):
            self.commit_to(self.published, index)
        self.pin(pinned)
        self.write_waivers(
            [{"member": MEMBER, "reason": "reviewed docs lag", "reopen": "#111 lands",
              "gitlink": pinned, "tip_tree": "0" * 40, "max_commits": 2}]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn("default tip tree", output)

    def test_waiver_missing_the_reopen_trigger_fails(self) -> None:
        self.publish(commits=2)
        tip = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        self.pin(tip)
        self.write_waivers([{"member": MEMBER, "reason": "because"}])
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn("WAIVER PROBLEM", output)
        self.assertIn("`member`, `reason`, `reopen`", output)
        self.assertIn("1 malformed waiver(s)", output)

    def test_waiver_with_a_blank_reason_fails(self) -> None:
        self.publish(commits=2)
        tip = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        self.pin(tip)
        self.write_waivers([{"member": MEMBER, "reason": "   ", "reopen": "a trigger"}])
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn("WAIVER PROBLEM", output)

    def test_bounded_waiver_schema_rejects_invalid_limit(self) -> None:
        self.publish(commits=2)
        tip = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        self.pin(tip)
        self.write_waivers(
            [{"member": MEMBER, "reason": "held", "reopen": "trigger",
              "gitlink": tip, "max_commits": 2}]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn("bounded waiver needs", output)
        self.assertIn("1 malformed waiver(s)", output)

    def test_unreachable_remote_reports_unavailable_not_a_pass(self) -> None:
        """The offline case: no measurement, so no clean verdict."""
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta(url=(self.root / "absent").as_posix())
        self.clone_member()
        self.pin(pinned)
        status, output = self.run_guard()
        self.assertEqual(status, 2, output)
        self.assertIn(f"UNAVAILABLE: {MEMBER}", output)
        self.assertIn("Not measured, so not clean", output)
        self.assertNotIn("atlas-pin-drift: OK", output)

    def test_drift_outranks_unavailability_in_the_exit_status(self) -> None:
        """A definite defect must not be masked by an unmeasured sibling."""
        self.publish(commits=2)
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        for index in range(2, 6):
            self.commit_to(self.published, index)
        self.pin(pinned)
        absent = self.root / "absent"
        (self.meta / ".gitmodules").write_text(
            f'[submodule "repos/{MEMBER}"]\n'
            f"\tpath = repos/{MEMBER}\n"
            f"\turl = {self.published.as_posix()}\n"
            '[submodule "repos/ghost"]\n'
            "\tpath = repos/ghost\n"
            f"\turl = {absent.as_posix()}\n",
            encoding="utf-8",
        )
        self.git(self.meta, "add", ".gitmodules")
        self.git(
            self.meta, "update-index", "--add", "--cacheinfo", f"160000,{pinned},repos/ghost"
        )
        self.git(self.meta, "commit", "--quiet", "-m", "register a second member")
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn(f"PIN DRIFT: {MEMBER}", output)
        self.assertIn("UNAVAILABLE: ghost", output)

    def test_waiver_for_an_unscanned_member_is_noted(self) -> None:
        self.publish(commits=2)
        tip = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        self.pin(tip)
        self.write_waivers(
            [{"member": "absent-member", "reason": "stale entry", "reopen": "a trigger"}]
        )
        status, output = self.run_guard()
        self.assertEqual(status, 0, output)
        self.assertIn("note: waiver for absent-member explains nothing in this scan", output)

    def test_non_main_default_branch_is_read_from_the_remote(self) -> None:
        """hephaestus publishes `master`; the default may not be assumed."""
        self.publish(commits=2, branch="master")
        pinned = self.git(self.published, "rev-parse", "HEAD")
        self.build_meta()
        self.clone_member()
        for index in range(2, 5):
            self.commit_to(self.published, index)
        self.pin(pinned)
        status, output = self.run_guard()
        self.assertEqual(status, 1, output)
        self.assertIn(f"PIN DRIFT: {MEMBER} -- 3 commit(s) behind master", output)


class PinDriftWaiverFileTestCase(unittest.TestCase):
    """The committed waiver file is itself part of the contract."""

    def test_committed_waivers_parse_and_declare_every_required_field(self) -> None:
        path = Path(guard.WAIVERS)
        waivers, problems = guard.load_waivers(path)
        self.assertEqual(problems, [], f"committed waiver file is malformed: {problems}")
        for member, entry in waivers.items():
            for field in guard.WAIVER_FIELDS:
                self.assertTrue(entry.get(field, "").strip(), f"{member} lacks {field}")

    def test_bounded_waiver_requires_a_string_tip_tree(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "waivers.json"
            path.write_text(json.dumps({"waivers": [{
                "member": "demo", "reason": "held", "reopen": "on release",
                "gitlink": "a" * 40, "tip_tree": None, "max_commits": 2,
            }]}), encoding="utf-8")
            waivers, problems = guard.load_waivers(path)
            self.assertEqual(waivers, {})
            self.assertEqual(len(problems), 1)


class FetchRefspecTestCase(unittest.TestCase):
    """The refspec `distance` passes to `git fetch` never targets a
    remote-tracking ref.

    ATLAS-ORIGIN-REF-CLOBBER-2026-09-21: a sweep force-fetching five
    different members' `main` -- each measured against a non-atlas (member)
    URL -- landed every one of them, in turn, in Atlas's own shared
    `refs/remotes/origin/main`. `distance()` measures against `url`, which
    is always a member's URL, never atlas's own, so every refspec this tool
    ever constructs is exercised here.
    """

    def test_every_refspec_targets_the_scratch_prefix(self) -> None:
        self.assertTrue(guard.FETCH_REFSPECS, "no refspecs to check")
        for spec in guard.FETCH_REFSPECS:
            self.assertTrue(spec.startswith("+"), f"refspec {spec!r} must force-update")
            _, _, dest = spec.partition(":")
            self.assertTrue(
                dest.startswith(guard.SCRATCH_REF_PREFIX),
                f"refspec {spec!r} destination {dest!r} must live under "
                f"{guard.SCRATCH_REF_PREFIX!r}",
            )

    def test_fetch_refspec_never_targets_remote_tracking_namespace(self) -> None:
        for branch in ("main", "master", "refs/heads/main", "release/2026.09"):
            spec = guard.fetch_refspec(branch)
            _, _, dest = spec.partition(":")
            self.assertFalse(
                dest.startswith("refs/remotes/"),
                f"fetch_refspec({branch!r}) = {spec!r} targets a remote-tracking ref",
            )

if __name__ == "__main__":
    unittest.main()
