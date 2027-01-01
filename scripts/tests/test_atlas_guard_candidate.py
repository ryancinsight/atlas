"""Actual shallow/dedicated Git fixtures and synthetic read-only API evidence."""
from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import stat
import sys
import tempfile
import unittest
import zlib
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas_guard_candidate as guard


class CandidateFixture:
    workflow = ".github/workflows/qualify.yml"
    workflow_bytes = b"name: qualification\n"
    repository = "ryancinsight/fixture"
    repo_id = 101
    pr_id = 202
    number = 228

    def __init__(self, root, *, equivalent=False):
        self.root = root
        self.origin = root / "origin"
        self.origin.mkdir()
        self.git(self.origin, "init", "--template=", "-q")
        self.git(self.origin, "config", "core.autocrlf", "false")
        self.git(self.origin, "checkout", "-b", "main")
        (self.origin / "Cargo.toml").write_bytes(b"[package]\nname='fixture'\nversion='0.1.0'\n")
        (self.origin / ".gitignore").write_bytes(b"hidden.cfg\n")
        wf = self.origin / self.workflow
        wf.parent.mkdir(parents=True)
        wf.write_bytes(self.workflow_bytes)
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-qm", "fork")
        self.fork = self.git(self.origin, "rev-parse", "HEAD")
        (self.origin / "base.txt").write_bytes(b"base\n")
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-qm", "base")
        self.base = self.git(self.origin, "rev-parse", "HEAD")
        self.git(self.origin, "checkout", "-qb", "feature", self.base if equivalent else self.fork)
        (self.origin / "head.txt").write_bytes(b"head\n")
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-qm", "head")
        self.head = self.git(self.origin, "rev-parse", "HEAD")
        self.git(self.origin, "checkout", "-q", "main")
        # A parent-looking message is not a parent header.
        self.git(self.origin, "merge", "--no-ff", "-m", "merge\n\nparent " + self.fork, "feature")
        self.merge = self.git(self.origin, "rev-parse", "HEAD")
        self.git(self.origin, "branch", "candidate", self.merge)
        self.head_root = self.clone("feature", "head", depth=2)
        self.merge_root = self.clone("candidate", "merge", depth=2)
        self.head_tree = self.git(self.head_root, "rev-parse", "HEAD^{tree}")
        self.merge_tree = self.git(self.merge_root, "rev-parse", "HEAD^{tree}")
        repo = {"id": self.repo_id, "full_name": self.repository, "default_branch": "main"}
        self.repo = repo
        association = {"id": self.pr_id, "number": self.number,
                       "base": {"sha": self.base, "ref": "main", "repo": repo},
                       "head": {"sha": self.head, "ref": "feature", "repo": repo}}
        pr = {**association, "state": "open", "merged": False, "mergeable": True,
              "mergeable_state": "blocked", "merge_commit_sha": self.merge}
        self.event = {"repository": repo, "number": self.number, "pull_request": pr}
        self.event_bytes = self.dump(self.event)
        self.b = guard.Binding(self.repository, self.repo_id, self.number, self.pr_id,
                               "main", "feature", self.base, self.head, self.merge,
                               self.head_tree, self.merge_tree, 303, self.workflow, self.merge,
                               guard.digest(self.workflow_bytes), 404, 1,
                               guard.digest(self.event_bytes), equivalent)
        self.env = guard.expected_environment(self.b)
        run = {"id": 404, "run_attempt": 1, "workflow_id": 303, "event": "pull_request",
               "path": self.workflow, "head_sha": self.head, "head_branch": "feature",
               "status": "in_progress", "conclusion": None, "repository": repo,
               "head_repository": repo, "referenced_workflows": [], "pull_requests": [association]}
        self.metadata = {
            "repository": repo,
            "current_base": self.ref("refs/heads/main", self.base),
            "pull_request": pr,
            "merge_ref": self.ref(f"refs/pull/{self.number}/merge", self.merge),
            "workflow": {"id": 303, "path": self.workflow, "state": "active"},
            "run": run, "attempt": deepcopy(run),
        }

    @staticmethod
    def git(repo, *args, data=None):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo),
                                        "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                                        "-c", "commit.gpgsign=false", *args], input=data).decode().strip()

    def clone(self, branch, name, depth):
        path = self.root / name
        subprocess.run(["git", "clone", "-q", "--template=", "-c", "core.autocrlf=false",
                        "--depth", str(depth), "--branch", branch, self.origin.as_uri(), str(path)],
                       check=True)
        return path

    @staticmethod
    def dump(obj):
        return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()

    @staticmethod
    def ref(name, sha):
        return {"ref": name, "object": {"type": "commit", "sha": sha}}

    def supplied(self, metadata=None):
        return guard.Metadata(**{key: self.dump(value) for key, value in
                                 (self.metadata if metadata is None else metadata).items()})

    def compare(self, *, b=None, root=None, metadata=None, event=None, env=None):
        binding = self.b if b is None else b
        raw = self.event_bytes if event is None else event
        return guard.compare_fixture(binding, self.head_root, root or self.merge_root,
                                     raw, self.env if env is None else env,
                                     self.supplied() if metadata is None else metadata)


class CandidateProofTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.f = CandidateFixture(Path(temp.name).resolve())

    def test_actual_depth_two_diverged_candidate_and_ordered_parent_message(self):
        f = self.f
        observed = f.compare()
        self.assertEqual(observed.parents, (f.base, f.head))
        self.assertEqual(observed.binding, f.b)
        self.assertNotEqual(f.head_tree, f.merge_tree)
        self.assertEqual(f.git(f.merge_root, "rev-parse", "--is-shallow-repository"), "true")
        self.assertNotEqual(subprocess.run(["git", "-C", str(f.merge_root), "cat-file", "-e", f.fork],
                                           capture_output=True).returncode, 0)
        with self.assertRaises(FrozenInstanceError):
            observed.binding.head = f.merge

    def test_depth_one_and_old_acquisition_seam(self):
        f = self.f
        event_path = f.root / "event.json"
        event_path.write_bytes(f.event_bytes)
        env = {**f.env, "GITHUB_EVENT_PATH": str(event_path)}
        with patch.dict(os.environ, env):
            self.assertEqual(guard.acquire_candidate(f.merge_root, f.base, f.head), f.merge)
            depth_one = f.clone("candidate", "one", depth=1)
            with self.assertRaises(guard.CandidateError):
                guard.acquire_candidate(depth_one, f.base, f.head)
        with self.assertRaises(guard.CandidateError):
            f.compare(root=depth_one)

    def test_kleio_equivalent_head_contract_separate_from_diverged_guard(self):
        f = self.f
        with self.assertRaises(guard.CandidateError):
            f.compare(b=replace(f.b, require_head_equivalence=True))
        other_dir = f.root / "equivalent"
        other_dir.mkdir()
        other = CandidateFixture(other_dir, equivalent=True)
        self.assertEqual(other.head_tree, other.merge_tree)
        self.assertEqual(other.compare().parents, (other.base, other.head))

    def test_replacement_and_graft_rejected_even_with_matching_tree(self):
        f = self.f
        alternate = f.git(f.merge_root, "commit-tree", f.merge_tree,
                          "-p", f.head, "-p", f.base, "-m", "replacement")
        f.git(f.merge_root, "replace", f.merge, alternate)
        # Unprotected cat-file sees forged headers despite the requested SHA.
        raw = subprocess.check_output(["git", "-C", str(f.merge_root), "cat-file", "commit", f.merge],
                                      env={k: v for k, v in os.environ.items()
                                           if k != "GIT_NO_REPLACE_OBJECTS"})
        self.assertEqual([line for line in raw.split(b"\n\n", 1)[0].splitlines()
                          if line.startswith(b"parent ")],
                         [("parent "+f.head).encode(), ("parent "+f.base).encode()])
        with self.assertRaisesRegex(guard.CandidateError, "replacement or graft"):
            f.compare()
        f.git(f.merge_root, "replace", "-d", f.merge)
        graft = f.merge_root / ".git/info/grafts"
        graft.parent.mkdir(exist_ok=True)
        graft.write_text(f"{f.merge} {f.head} {f.base}\n")
        with self.assertRaisesRegex(guard.CandidateError, "replacement or graft"):
            f.compare()

    def test_raw_git_object_bytes_rehash_commit_and_blob(self):
        f = self.f
        workflow = f.git(f.origin, "rev-parse", f.merge + ":" + f.workflow)
        for kind, oid in (("commit", f.merge), ("blob", workflow)):
            original = guard.object_bytes(f.origin, kind, oid)
            changed = original[:-1] + bytes([original[-1] ^ 1])
            self.assertEqual(len(changed), len(original))
            # Synthesize a corrupt loose object under the old filename. Git
            # cat-file can report the old OID/type/length and return new bytes.
            loose = f.origin / ".git/objects" / oid[:2] / oid[2:]
            stored = loose.read_bytes()
            mode = stat.S_IMODE(loose.stat().st_mode)
            loose.chmod(mode | stat.S_IWRITE)
            try:
                loose.write_bytes(zlib.compress(f"{kind} {len(changed)}\0".encode() + changed))
                raw = subprocess.check_output(["git", "--no-replace-objects", "-C", str(f.origin),
                                               "cat-file", kind, oid])
                self.assertEqual(raw, changed)
                with self.assertRaisesRegex(guard.CandidateError, "content does not match OID"):
                    guard.object_bytes(f.origin, kind, oid)
            finally:
                loose.write_bytes(stored)
                loose.chmod(mode)
            self.assertEqual(guard.object_bytes(f.origin, kind, oid), original)

    def test_extra_parent_and_wrong_merge_commit_reject(self):
        f = self.f
        extra = f.git(f.origin, "commit-tree", f.merge_tree, "-p", f.base, "-p", f.head,
                      "-p", f.fork, "-m", "octopus")
        f.git(f.origin, "branch", "octopus", extra)
        root = f.clone("octopus", "extra", depth=2)
        with self.assertRaisesRegex(guard.CandidateError, "exact ordered PR parents"):
            guard.ordered_parents(root, extra, f.base, f.head)
        with self.assertRaisesRegex(guard.CandidateError, "not event merge"):
            guard.ordered_parents(f.merge_root, extra, f.base, f.head)

    def test_wrong_parent_order_event_and_workflow_identity(self):
        f = self.f
        with self.assertRaises(guard.CandidateError):
            guard.ordered_parents(f.merge_root, f.merge, f.head, f.base)
        for field, value in (("head_tree", "0"*40), ("merge_tree", "0"*40),
                             ("workflow_commit", "0"*40), ("workflow_sha256", "0"*64)):
            with self.subTest(field=field), self.assertRaises(guard.CandidateError):
                changed = replace(f.b, **{field: value})
                f.compare(b=changed, env=guard.expected_environment(changed))
        for key, value in f.env.items():
            with self.subTest(key=key), self.assertRaises(guard.CandidateError):
                f.compare(env={**f.env, key: value + "-wrong"})

    def test_live_current_ref_changes_while_pr_event_and_run_stay_old(self):
        f = self.f
        before = f.compare()
        # Advance the real synthetic origin ref; PR and run retain old base.
        actual = f.git(f.origin, "commit-tree", f.merge_tree, "-p", f.base, "-m", "advanced")
        f.git(f.origin, "update-ref", "refs/heads/main", actual)
        later = deepcopy(f.metadata)
        later["current_base"] = f.ref("refs/heads/main", actual)
        self.assertEqual(before.binding.base, f.base)
        with self.assertRaisesRegex(guard.CandidateError, "current Git reference differs"):
            f.compare(metadata=f.supplied(later))

    def test_metadata_rejects_wrong_pr_workflow_merge_and_attempt(self):
        f = self.f
        cases = (
            ("repository", "id", True), ("repository", "default_branch", "other"),
            ("pull_request", "number", 229), ("pull_request", "id", 100),
            ("pull_request", "merged", True), ("pull_request", "mergeable_state", "behind"),
            ("pull_request", "merge_commit_sha", f.head), ("merge_ref", "ref", "refs/heads/main"),
            ("current_base", "object", {"type":"tag","sha":f.base}),
            ("merge_ref", "object", {"type":"commit","sha":f.head}),
            ("workflow", "id", 306), ("workflow", "path", ".github/workflows/other.yml"),
            ("workflow", "state", "disabled_manually"), ("run", "event", "pull_request_target"),
            ("run", "head_sha", f.merge), ("run", "pull_requests", []),
            ("run", "pull_requests", [f.metadata["run"]["pull_requests"][0]]*2),
            ("run", "referenced_workflows", [{}]), ("run", "run_attempt", 2),
            ("attempt", "status", "completed"), ("attempt", "workflow_id", 999),
        )
        for section, field, value in cases:
            m = deepcopy(f.metadata)
            m[section][field] = value
            with self.subTest(section=section, field=field), self.assertRaises(guard.CandidateError):
                f.compare(metadata=f.supplied(m))
        for section, field in (("run", "conclusion"), ("run", "pull_requests"),
                               ("pull_request", "merge_commit_sha"), ("workflow", "state")):
            m = deepcopy(f.metadata)
            del m[section][field]
            with self.assertRaises(guard.CandidateError):
                f.compare(metadata=f.supplied(m))
        for side in ("head", "base"):
            m = deepcopy(f.metadata)
            m["run"]["pull_requests"][0][side]["repo"]["id"] = 999
            with self.assertRaises(guard.CandidateError):
                f.compare(metadata=f.supplied(m))

    def test_event_fields_reject_with_recomputed_digest(self):
        f = self.f
        paths = (
            (("repository", "id"), 999), (("repository", "full_name"), "other/repo"),
            (("number",), 229), (("pull_request", "id"), 999),
            (("pull_request", "number"), 229), (("pull_request", "state"), "closed"),
            (("pull_request", "merged"), True), (("pull_request", "merge_commit_sha"), f.head),
            (("pull_request", "base", "sha"), f.head), (("pull_request", "head", "sha"), f.base),
            (("pull_request", "base", "ref"), "other"), (("pull_request", "head", "ref"), "other"),
            (("pull_request", "base", "repo", "id"), 999),
            (("pull_request", "head", "repo", "id"), 999),
            (("pull_request", "base", "repo", "full_name"), "other/repo"),
            (("pull_request", "head", "repo", "full_name"), "other/repo"),
        )
        for path, wrong in paths:
            event = deepcopy(f.event)
            item = event
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] = wrong
            mutated = f.dump(event)
            changed = replace(f.b, event_sha256=guard.digest(mutated))
            with self.subTest(path=path), self.assertRaises(guard.CandidateError):
                f.compare(b=changed, event=mutated)

    def test_malformed_nested_metadata_maps_fail_typed(self):
        f = self.f
        for section, field in (("current_base", "object"), ("merge_ref", "object"),
                               ("pull_request", "base"), ("pull_request", "head")):
            for invalid in (None, [], 1, "foreign"):
                m = deepcopy(f.metadata)
                m[section][field] = invalid
                with self.subTest(section=section, invalid=invalid), self.assertRaises(guard.CandidateError):
                    f.compare(metadata=f.supplied(m))
        for side in ("head", "base"):
            m = deepcopy(f.metadata)
            m["pull_request"][side]["repo"] = None
            with self.assertRaises(guard.CandidateError):
                f.compare(metadata=f.supplied(m))
        m = deepcopy(f.metadata)
        m["run"]["pull_requests"] = [None]
        with self.assertRaises(guard.CandidateError):
            f.compare(metadata=f.supplied(m))

    def test_strict_json_duplicate_and_invalid_numeric_reject(self):
        f = self.f
        for malformed in (b'{"repository":{},"repository":{}}', b'{"value":NaN}',
                          b'{"value":Infinity}', b'{"value":1e999}', b'{"nested":[{"v":-1e999}]}',
                          b"[]", b"", b" "*(guard.MAX_EVENT_BYTES+1)):
            with self.subTest(size=len(malformed)), self.assertRaises(guard.CandidateError):
                changed = replace(f.b, event_sha256=guard.digest(malformed))
                f.compare(b=changed, event=malformed)
        raw = f.supplied()
        with self.assertRaises(guard.CandidateError):
            f.compare(metadata=replace(raw, run=b'{"id":404,"id":404}'))
        # Even unrelated nested overflow in otherwise exact metadata rejects.
        with self.assertRaisesRegex(guard.CandidateError, "nonfinite candidate JSON"):
            f.compare(metadata=replace(raw, run=raw.run[:-1] + b',"ignored":[1e999]}'))
        self.assertEqual(guard.parse_object(b'{"v":[1,-0.5,1e300]}', 100)["v"], [1, -0.5, 1e300])

    def test_hidden_source_and_root_alias_fail_closed(self):
        f = self.f
        target = f.head_root / "Cargo.toml"
        original = target.read_bytes()
        f.git(f.head_root, "update-index", "--assume-unchanged", "Cargo.toml")
        target.write_bytes(b"changed")
        self.assertEqual(f.git(f.head_root, "status", "--porcelain"), "")
        with self.assertRaises(guard.CandidateError):
            f.compare()
        f.git(f.head_root, "update-index", "--no-assume-unchanged", "Cargo.toml")
        target.write_bytes(original)
        hidden = f.merge_root / "hidden.cfg"
        hidden.write_bytes(b"untracked ignored")
        self.assertEqual(f.git(f.merge_root, "status", "--porcelain"), "")
        with self.assertRaises(guard.CandidateError):
            f.compare()
        hidden.unlink()
        f.git(f.head_root, "update-index", "--skip-worktree", "Cargo.toml")
        with self.assertRaises(guard.CandidateError):
            f.compare()
        f.git(f.head_root, "update-index", "--no-skip-worktree", "Cargo.toml")
        with self.assertRaises(guard.CandidateError):
            guard.compare_fixture(f.b, f.head_root, f.head_root, f.event_bytes, f.env, f.supplied())


if __name__ == "__main__":
    unittest.main()
