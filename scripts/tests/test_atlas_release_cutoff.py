"""Synthetic official API controls; no uploads, tokens, network or Cargo."""
from copy import deepcopy
from dataclasses import replace
import json
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas_release_cutoff import (Cutoff, Evidence, Invocation, Job, Policy, Qualification,
                                  Target, Workflow, reviewed_policy, snapshot, recheck, verify_artifact_bytes)

SHA = "a" * 40
REPO = "ryancinsight/fixture"
REPO_ID = 126
ROOT = f"repos/{REPO}"
NATIVE = (
    Qualification(Workflow(12, ".github/workflows/wgpu.yml"), ("push", "workflow_dispatch"),
                  (Job("Software adapter", ((1, "Checkout", "success"), (2, "Run contracts", "success"),
                                            (3, "Upload evidence", "success"), (8, "Post Checkout", "success"))),)),
    Qualification(Workflow(13, ".github/workflows/metal.yml"), ("push", "workflow_dispatch"),
                  (Job("Metal adapter", ((1, "Checkout", "success"), (2, "Run contracts", "success"),
                                          (3, "Upload evidence", "success"), (5, "Optional statistics", "skipped"),
                                          (9, "Post Checkout", "success"))),)),
)
PUBLISH = Workflow(11, ".github/workflows/rust-release.yml",
                   (("ryancinsight/atlas/.github/workflows/crates-publish-pending.yml@" + "b" * 40, "b" * 40),))
TARGET = Target(REPO, REPO_ID, "master", SHA, "fixture-wgpu", "0.2.0")
POLICY = Policy(TARGET, PUBLISH, NATIVE)
INVOCATION = Invocation(20, 1, "push")


class API:
    """Return independently controlled shapes matching observed Actions REST metadata."""
    def __init__(self):
        self.target = TARGET
        self.head = SHA
        self.tag_target = SHA
        self.workflows = {w.id: w for w in (PUBLISH, *(q.workflow for q in NATIVE))}
        self.runs = {20: self.run(PUBLISH, 20, "push", "in_progress", None),
                     21: self.run(NATIVE[0].workflow, 21, "push", "completed", "success"),
                     22: self.run(NATIVE[1].workflow, 22, "push", "completed", "success")}
        self.jobs = {21: self.job(NATIVE[0], 21, 101),
                     22: self.job(NATIVE[1], 22, 102)}
        self.listed = None
        self.attempts = {}
        self.truncate = False
        self.digests = {12: "c" * 64, 13: "d" * 64}
        self.artifacts = {91: self.artifact(91, 21), 92: self.artifact(92, 22)}

    def artifact(self, artifact_id, run_id):
        run, job = self.runs[run_id], self.jobs[run_id][0]
        raw = f"synthetic artifact {run_id}".encode()
        digest = hashlib.sha256(raw).hexdigest()
        return {"id": artifact_id,
                "name": f"atlas-qualification-{run['workflow_id']}-{run_id}-1-{job['id']}",
                "expired": False, "digest": "sha256:" + digest, "size_in_bytes": len(raw),
                "workflow_run": {"id": run_id, "head_sha": SHA, "head_branch": "master",
                                 "repository_id": REPO_ID, "head_repository_id": REPO_ID}}

    def run(self, w, run_id, event, status, conclusion):
        repository = {"id": REPO_ID, "full_name": REPO}
        return {"repository": repository, "head_repository": deepcopy(repository),
                "id": run_id, "run_number": run_id, "run_attempt": 1,
                "workflow_id": w.id, "path": w.path, "head_sha": SHA,
                "head_branch": self.target.branch, "event": event, "status": status,
                "conclusion": conclusion,
                "referenced_workflows": [{"path": p, "sha": s} for p, s in w.references]}

    @staticmethod
    def job(q, run_id, job_id):
        jobs = []
        for policy in q.jobs:
            steps = policy.steps
            jobs.append({"name": policy.name, "id": job_id, "run_id": run_id,
                         "run_attempt": 1, "head_sha": SHA, "status": "completed",
                         "conclusion": "success", "steps": [
                             {"name": name, "number": i, "status": "completed", "conclusion": status}
                             for i, name, status in steps]})
        return jobs

    def read(self, endpoint, **options):
        if endpoint == ROOT:
            data = {"id": REPO_ID, "full_name": REPO, "default_branch": "master"}
        elif endpoint == ROOT + "/git/ref/heads/master":
            data = {"ref": "refs/heads/master", "object": {"type": "commit", "sha": self.head}}
        elif endpoint == ROOT + "/git/ref/tags/" + str(self.target.tag):
            data = {"ref": "refs/tags/" + self.target.tag, "object": {"type": "tag", "sha": "e" * 40}}
        elif endpoint == ROOT + "/git/tags/" + "e" * 40:
            data = {"sha": "e" * 40, "tag": self.target.tag,
                    "object": {"type": "commit", "sha": self.tag_target}}
        elif "/actions/workflows/" in endpoint:
            url = urlparse(endpoint)
            w = int(url.path.split("/")[5])
            if url.path.endswith("/runs"):
                assert options == {"pages": True}
                event = parse_qs(url.query)["event"][0]
                source = self.listed if self.listed is not None else self.runs
                records = [r for r in source.values() if r["workflow_id"] == w and r["event"] == event]
                data = [{"total_count": len(records) + int(self.truncate), "workflow_runs": records}]
            else:
                data = {"id": w, "path": self.workflows[w].path, "state": "active"}
        elif "/actions/artifacts/" in endpoint:
            data = self.artifacts.get(int(endpoint.rsplit("/", 1)[1]), {})
        elif "/actions/runs/" in endpoint:
            parts = urlparse(endpoint).path.split("/")
            run_id = int(parts[5])
            if parts[-1] == "jobs":
                assert options == {"pages": True}
                data = [{"total_count": len(self.jobs[run_id]), "jobs": self.jobs[run_id]}]
            elif "attempts" in parts:
                data = self.attempts.get(run_id, self.runs[run_id])
            else:
                data = self.runs[run_id]
        else:
            raise AssertionError(endpoint)
        return json.dumps(data).encode()

    def evidence(self, target, q, run, jobs):
        # Synthetic evidence adapter only. Production must authenticate the
        # actual job upload marker, artifact bytes and native trace.
        identifier = {12: 91, 13: 92}[q.workflow.id]
        raw = f"synthetic artifact {run['id']}".encode()
        digest = hashlib.sha256(raw).hexdigest()
        artifact = verify_artifact_bytes(target, run, jobs[0], identifier, digest,
                                         self.artifacts[identifier], raw)
        return Evidence(self.digests[q.workflow.id], (artifact,))

    def capture(self, policy=POLICY, invocation=INVOCATION):
        return snapshot(policy, invocation, self.evidence, self.read)


class CutoffControls(unittest.TestCase):
    def test_no_production_policy_can_be_selected(self):
        with self.assertRaisesRegex(ValueError, "no independently reviewed"):
            reviewed_policy(TARGET)

    def test_exact_two_native_lanes_and_current_publisher(self):
        api = API()
        initial = api.capture()
        self.assertIsInstance(initial, Cutoff)
        self.assertEqual([w.job_ids for w in initial.witnesses], [(101,), (102,)])
        self.assertEqual(recheck(initial, POLICY, api.evidence, api.read), initial)

    def test_newer_failure_or_pending_run_cannot_use_older_green(self):
        for status, conclusion in (("completed", "failure"), ("queued", None), ("in_progress", None)):
            api = API()
            api.runs[23] = api.run(NATIVE[0].workflow, 23, "workflow_dispatch", status, conclusion)
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "latest qualification"):
                api.capture()

    def test_latest_attempt_changes_after_list_or_between_evidence_checks(self):
        api = API()
        api.listed = deepcopy(api.runs)
        api.runs[21]["run_attempt"] = 2
        with self.assertRaisesRegex(ValueError, "attempt changed"):
            api.capture()
        api = API()
        def changed(target, q, run, jobs):
            if q.workflow.id == 13:
                api.runs[21]["run_attempt"] = 2
                api.runs[21]["status"] = "queued"
                api.runs[21]["conclusion"] = None
            return api.evidence(target, q, run, jobs)
        with self.assertRaisesRegex(ValueError, "latest qualification"):
            snapshot(POLICY, INVOCATION, changed, api.read)

    def test_exact_attempt_and_identity_even_if_list_green(self):
        api = API()
        api.attempts[21] = dict(api.runs[21], run_attempt=2)
        with self.assertRaisesRegex(ValueError, "wrong qualification attempt"):
            api.capture()
        for key, value in (("workflow_id", 99), ("head_branch", "feature"),
                           ("head_sha", "0" * 40), ("path", ".github/workflows/other.yml"),
                           ("repository", {"id": 7, "full_name": "foreign/fixture"}),
                           ("referenced_workflows", [{"path": "foreign/path@main", "sha": "0" * 40}])):
            api = API()
            api.runs[21][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                api.capture()
        api = API()
        del api.runs[21]["referenced_workflows"]
        with self.assertRaisesRegex(ValueError, "missing workflow invocation references"):
            api.capture()
        api = API()
        api.runs[20]["referenced_workflows"][0]["sha"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "unreviewed workflow invocation"):
            api.capture()

    def test_no_truncated_or_duplicate_results(self):
        api = API()
        api.truncate = True
        with self.assertRaisesRegex(ValueError, "truncated"):
            api.capture()
        api = API()
        api.runs[23] = deepcopy(api.runs[21])
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            api.capture()

    def test_required_job_step_omission_and_failure_cannot_pass(self):
        for mutation in ("missing-job", "extra-job", "wrong-attempt", "missing-step",
                         "skipped-required", "failed-required", "wrong-skip", "duplicate-step"):
            api = API()
            jobs = api.jobs[22]
            if mutation == "missing-job":
                jobs.clear()
            elif mutation == "extra-job":
                jobs.append(deepcopy(jobs[0]))
            elif mutation == "wrong-attempt":
                jobs[0]["run_attempt"] = 2
            else:
                steps = jobs[0]["steps"]
                if mutation == "missing-step":
                    steps.pop()
                elif mutation == "duplicate-step":
                    steps.append(deepcopy(steps[0]))
                elif mutation == "wrong-skip":
                    steps[-2]["conclusion"] = "success"
                else:
                    steps[0]["conclusion"] = "skipped" if mutation == "skipped-required" else "failure"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                api.capture()

    def test_new_source_tag_and_publisher_attempt_stop_cutoff(self):
        api = API()
        initial = api.capture()
        api.head = "0" * 40
        with self.assertRaisesRegex(ValueError, "default head"):
            recheck(initial, POLICY, api.evidence, api.read)
        api = API()
        initial = api.capture()
        api.runs[20]["run_attempt"] = 2
        with self.assertRaisesRegex(ValueError, "no longer current"):
            recheck(initial, POLICY, api.evidence, api.read)
        api = API()
        tagged = replace(TARGET, tag="crate-fixture-wgpu-v0.2.0")
        policy = replace(POLICY, target=tagged)
        api.target = tagged
        api.runs[20].update(event="release", head_branch=tagged.tag)
        initial = api.capture(policy, Invocation(20, 1, "release"))
        api.tag_target = "0" * 40
        with self.assertRaisesRegex(ValueError, "release tag no longer"):
            recheck(initial, policy, api.evidence, api.read)

    def test_changed_or_missing_native_evidence_stops_cutoff(self):
        api = API()
        initial = api.capture()
        api.digests[12] = "e" * 64
        with self.assertRaisesRegex(ValueError, "qualification changed"):
            recheck(initial, POLICY, api.evidence, api.read)
        api.digests[12] = None
        with self.assertRaisesRegex(ValueError, "evidence unavailable"):
            api.capture()

    def test_artifact_cannot_self_attest_or_use_another_attempt(self):
        api = API()
        run, job = api.runs[21], api.jobs[21][0]
        raw = b"synthetic artifact bytes, not a verified native trace"
        digest = hashlib.sha256(raw).hexdigest()
        meta = {"id": 91, "name": "atlas-qualification-12-21-1-101", "expired": False,
                "digest": "sha256:" + digest, "size_in_bytes": len(raw), "workflow_run": {
                    "id": 21, "head_sha": SHA, "repository_id": REPO_ID,
                    "head_repository_id": REPO_ID, "head_branch": "master"}}
        self.assertEqual(verify_artifact_bytes(TARGET, run, job, 91, digest, meta, raw).sha256, digest)
        for change in ({"name": "atlas-qualification-12-21-2-101"}, {"id": 92},
                       {"expired": True}, {"digest": "sha256:" + "f" * 64},
                       {"workflow_run": dict(meta["workflow_run"], head_sha="f" * 40)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify_artifact_bytes(TARGET, run, job, 91, digest, {**meta, **change}, raw)
        forged = b"self-reported replacement bytes"
        forged_digest = hashlib.sha256(forged).hexdigest()
        with self.assertRaisesRegex(ValueError, "mismatched"):
            verify_artifact_bytes(TARGET, run, job, 91, digest,
                                  {**meta, "digest": "sha256:" + forged_digest}, forged)

    def test_strict_positive_identifier_types_and_reference_paths(self):
        for value in (12.0, True, 0, -1):
            api = API()
            api.runs[21]["workflow_id"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                api.capture()
        for path in ("@" + "b" * 40, "foreign/path@" + "b" * 40,
                     "foreign/atlas/.github/workflows/ok.yml@" + "b" * 40,
                     "ryancinsight/../.github/workflows/ok.yml@" + "b" * 40):
            workflow = replace(PUBLISH, references=((path, "b" * 40),))
            with self.subTest(path=path), self.assertRaises(ValueError):
                API().capture(replace(POLICY, publisher=workflow))
        for value in (11.0, True):
            api = API()
            read = api.read
            def invalid(endpoint, **options):
                obj = json.loads(read(endpoint, **options))
                if endpoint.endswith("/actions/workflows/11"):
                    obj["id"] = value
                return json.dumps(obj).encode()
            with self.assertRaises(ValueError):
                snapshot(POLICY, INVOCATION, api.evidence, invalid)
        for field in ("id", "repository_id", "head_repository_id"):
            api = API()
            origin = api.artifacts[91]["workflow_run"]
            origin[field] = float(origin[field])
            with self.subTest(field=field), self.assertRaises(ValueError):
                api.capture()
        api = API()
        api.artifacts[91]["id"] = 91.0
        with self.assertRaises(ValueError):
            api.capture()

    def test_exact_step_order_numbers_post_slots_and_global_job_ids(self):
        for mutation in ("swap", "number", "missing-post", "float-number"):
            api = API()
            steps = api.jobs[21][0]["steps"]
            if mutation == "swap":
                steps[1], steps[2] = steps[2], steps[1]
            elif mutation == "missing-post":
                steps.pop()
            else:
                steps[2]["number"] = 999 if mutation == "number" else 3.0
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                api.capture()
        api = API()
        api.jobs[22][0]["id"] = 101
        api.artifacts[92]["name"] = "atlas-qualification-13-22-1-101"
        with self.assertRaisesRegex(ValueError, "cross-lane"):
            api.capture()

    def test_final_artifact_seal_rejects_disappearance_expiry_and_change(self):
        for attr in ("delete", "expired", "digest", "size_in_bytes", "id"):
            api = API()
            initial = api.capture()
            def changed(target, q, run, jobs):
                evidence = api.evidence(target, q, run, jobs)
                if q.workflow.id == 13:
                    if attr == "delete":
                        del api.artifacts[91]
                    else:
                        api.artifacts[91][attr] = {"expired": True, "digest": None,
                                                   "size_in_bytes": 1, "id": 91.0}[attr]
                return evidence
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                recheck(initial, POLICY, changed, api.read)

    def test_policy_identity_bound_even_when_live_numeric_id_same(self):
        api = API()
        initial = api.capture()
        publisher = replace(PUBLISH, path=".github/workflows/replacement.yml")
        api.workflows[11] = publisher
        api.runs[20]["path"] = publisher.path
        with self.assertRaisesRegex(ValueError, "policy changed"):
            recheck(initial, replace(POLICY, publisher=publisher), api.evidence, api.read)

    def test_reviewed_policy_rejects_aliased_target_lookup(self):
        with patch("atlas_release_cutoff.TRUSTED_CUTOFF_POLICIES", {TARGET: POLICY}):
            self.assertEqual(reviewed_policy(TARGET), POLICY)
            alias = replace(TARGET, repository_id=float(TARGET.repository_id))
            self.assertEqual(alias, TARGET)  # Numeric dataclass/hash alias.
            with self.assertRaisesRegex(ValueError, "invalid reviewed release target"):
                reviewed_policy(alias)

    def test_callback_receipt_rejects_noncanonical_size_before_seal_comparison(self):
        api = API()
        def altered(target, q, run, jobs):
            evidence = api.evidence(target, q, run, jobs)
            receipt = evidence.artifacts[0]
            forged = replace(receipt, size=float(receipt.size))
            self.assertEqual(forged, receipt)
            return replace(evidence, artifacts=(forged,))
        with self.assertRaisesRegex(ValueError, "artifact inventory"):
            snapshot(POLICY, INVOCATION, altered, api.read)

    def test_direct_dispatch_is_not_a_publication_route(self):
        api = API()
        with self.assertRaisesRegex(ValueError, "publication event"):
            api.capture(invocation=Invocation(20, 1, "workflow_dispatch"))


if __name__ == "__main__":
    unittest.main()
