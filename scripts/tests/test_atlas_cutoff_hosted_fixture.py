"""Synthetic REST controls for the nonproduction hosted qualification."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
from io import BytesIO
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas_cutoff_hosted_fixture import (Fixture, GROUP, PAYLOAD, PRODUCER, REPOSITORY,
                                          STEPS, VERIFIER, VERIFIER_STEPS, WORKFLOW, download_fixture,
                                          generate, verify)
from test_atlas_cutoff_evidence import stamp

F = Fixture(126, "a"*40, "fixture", 21, 1, "pull_request")
ROOT = f"repos/{REPOSITORY}/actions"


class API:
    def __init__(self):
        repo = dict(id=F.repo_id, full_name=REPOSITORY)
        self.run = dict(repository=repo, head_repository=deepcopy(repo), id=F.run_id,
                        run_number=11, run_attempt=F.attempt, workflow_id=12, path=WORKFLOW,
                        head_sha=F.source, head_branch=F.branch, event=F.event,
                        status="in_progress", conclusion=None, referenced_workflows=[])
        self.attempt = None
        self.job = dict(id=101, name=PRODUCER, run_id=F.run_id, run_attempt=F.attempt,
                        head_sha=F.source, status="completed", conclusion="success",
                        steps=[dict(number=n, name=name, status="completed", conclusion="success",
                                    started_at=f"2027-01-01T00:00:{n:02}Z",
                                    completed_at=f"2027-01-01T00:00:{n+1:02}Z")
                               for n, name in zip((1,2,3,4,5,9,10), STEPS)])
        self.verifier = dict(id=102, name=VERIFIER, run_id=F.run_id, run_attempt=F.attempt,
                             head_sha=F.source, status="in_progress", conclusion=None,
                             steps=[dict(name=VERIFIER_STEPS[0], number=1,
                                         status="completed", conclusion="success"),
                                    dict(name=VERIFIER_STEPS[1], number=2,
                                         status="completed", conclusion="success"),
                                    dict(name=VERIFIER_STEPS[2], number=3,
                                         status="in_progress", conclusion=None)])
        self.jobs = [self.job, self.verifier]
        self.total = None
        self.artifact = None
        self.raw = self.log = b""
        self.downloads = []

    def read(self, endpoint, **kw):
        if endpoint == ROOT + "/runs/21":
            obj = self.run
        elif endpoint == ROOT + "/runs/21/attempts/1":
            obj = self.attempt or self.run
        elif endpoint == ROOT + "/workflows/12":
            obj = dict(id=12, path=WORKFLOW, state="active")
        elif endpoint == ROOT + "/runs/21/attempts/1/jobs?per_page=100":
            if kw != {"pages": True}:
                raise AssertionError(kw)
            obj = [dict(total_count=self.total if self.total is not None else len(self.jobs),
                        jobs=self.jobs)]
        elif endpoint == ROOT + "/jobs/101/logs":
            if kw != {"raw_log": True}:
                raise AssertionError(kw)
            return self.log
        elif endpoint == ROOT + "/artifacts/91":
            obj = self.artifact
        else:
            raise AssertionError(endpoint)
        return json.dumps(obj).encode()

    def prepare(self, f=F):
        self.job["status"] = "in_progress"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"payload"
            name = generate(f, path, self.read)
            output = BytesIO()
            with ZipFile(output, "w") as archive:
                for file in path.iterdir():
                    archive.write(file, file.name)
            self.raw = output.getvalue()
        digest = hashlib.sha256(self.raw).hexdigest()
        self.artifact = dict(id=91, name=name, expired=False, digest="sha256:"+digest,
                             size_in_bytes=len(self.raw), workflow_run=dict(id=f.run_id,
                             head_sha=f.source, head_branch=f.branch, repository_id=f.repo_id,
                             head_repository_id=f.repo_id))
        self.log = stamp("##[group]"+GROUP, "00:00:05.2") + stamp("##[endgroup]", "00:00:05.3")
        self.log += stamp("Atlas qualification artifact ID 91 SHA-256 "+digest, "00:00:05.4")
        self.job["status"] = "completed"

    def complete(self):
        self.run.update(status="completed", conclusion="success")
        self.verifier.update(status="completed", conclusion="success",
                             steps=[dict(name=name, number=n, status="completed", conclusion="success")
                                    for n, name in zip((1,2,3,6,7), VERIFIER_STEPS)])

    def download(self, endpoint):
        self.downloads.append(endpoint)
        if endpoint != ROOT+"/artifacts/91/zip":
            raise AssertionError(endpoint)
        return self.raw


class HostedControls(unittest.TestCase):
    def test_actual_fixture_generation_then_exact_synthetic_rest_verification(self):
        api = API()
        api.prepare()
        receipt = verify(F, api.read, api.download)
        self.assertEqual(receipt.id, 91)
        self.assertEqual(api.downloads, [ROOT+"/artifacts/91/zip"])

    def test_fail_closed_on_wrong_or_missing_producer_marker_and_metadata(self):
        for mutation in ("skipped", "wrong-step", "missing-marker", "foreign-repo", "wrong-attempt",
                         "truncated", "duplicate", "wrong-artifact", "expired", "changed-run",
                         "wrong-ref", "wrong-source"):
            api = API()
            api.prepare()
            if mutation == "skipped":
                api.job["steps"][3]["conclusion"] = "skipped"
            elif mutation == "wrong-step":
                api.job["steps"][4]["name"] = "foreign marker step"
            elif mutation == "missing-marker":
                api.log = stamp("not a marker")
            elif mutation == "foreign-repo":
                api.run["head_repository"]["id"] = 127
            elif mutation == "wrong-attempt":
                api.job["run_attempt"] = 2
            elif mutation == "truncated":
                api.total = 3
            elif mutation == "duplicate":
                api.jobs.append(deepcopy(api.job))
            elif mutation == "wrong-artifact":
                api.artifact["name"] = "atlas-qualification-12-21-2-101"
            elif mutation == "expired":
                api.artifact["expired"] = True
            elif mutation == "changed-run":
                api.attempt = dict(api.run, run_number=99)
            elif mutation == "wrong-ref":
                api.run["head_branch"] = "another"
            elif mutation == "wrong-source":
                api.run["head_sha"] = "f"*40
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                verify(F, api.read, api.download)
            self.assertFalse(api.downloads)

    def test_manual_completed_fixture_current_attempt_and_scope(self):
        api = API()
        f = replace(F,event="workflow_dispatch")
        api.run["event"] = f.event
        api.prepare(f)
        api.complete()
        self.assertEqual(verify(f, api.read, api.download, completed=True).id,91)
        api.verifier["conclusion"] = "failure"
        with self.assertRaises(ValueError):
            verify(f, api.read, api.download, completed=True)
        api = API()
        api.prepare()
        with self.assertRaises(ValueError):
            verify(F, api.read, api.download, completed=True)
        with self.assertRaises(ValueError):
            verify(replace(F, event="release"),api.read,api.download)

    def test_post_download_verifier_and_run_drift_fails_in_both_modes(self):
        for completed in (False, True):
            for mutation in ("identifier", "cancelled", "failure", "disappears", "run_number"):
                api = API()
                f = replace(F, event="workflow_dispatch") if completed else F
                api.run["event"] = f.event
                api.prepare(f)
                if completed:
                    api.complete()
                def changed(endpoint):
                    payload = api.download(endpoint)
                    if mutation == "identifier":
                        api.verifier["id"] = 202
                    elif mutation == "cancelled":
                        api.verifier["status"] = "cancelled"
                    elif mutation == "failure":
                        api.verifier["conclusion"] = "failure"
                    elif mutation == "disappears":
                        api.jobs.remove(api.verifier)
                    elif mutation == "run_number":
                        api.run["run_number"] = 99
                    return payload
                with self.subTest(completed=completed, mutation=mutation), self.assertRaises(ValueError):
                    verify(f, api.read, changed, completed=completed)

    def test_active_verifier_progress_may_change_without_identity_drift(self):
        api = API()
        api.prepare()
        def progress(endpoint):
            payload = api.download(endpoint)
            api.verifier["steps"][-1].update(status="completed", conclusion="success")
            api.verifier["steps"].append(dict(name=VERIFIER_STEPS[3], number=6,
                                              status="in_progress", conclusion=None))
            return payload
        self.assertEqual(verify(F, api.read, progress).id, 91)

    def test_numeric_aliases_in_final_producer_and_verifier_steps_are_rejected(self):
        for completed in (False, True):
            for mutation in ("producer-upload-float", "producer-setup-bool", "verifier-float",
                             "verifier-step-name", "verifier-step-regress"):
                api = API()
                f = replace(F, event="workflow_dispatch") if completed else F
                api.run["event"] = f.event
                api.prepare(f)
                if completed:
                    api.complete()
                def changed(endpoint):
                    payload = api.download(endpoint)
                    if mutation == "producer-upload-float":
                        api.job["steps"][3]["number"] = 4.0
                    elif mutation == "producer-setup-bool":
                        api.job["steps"][0]["number"] = True
                    elif mutation == "verifier-float":
                        api.verifier["steps"][0]["number"] = 1.0
                    elif mutation == "verifier-step-name":
                        api.verifier["steps"][0]["name"] = "different setup"
                    elif mutation == "verifier-step-regress":
                        api.verifier["steps"][0].update(status="queued", conclusion=None)
                    return payload
                with self.subTest(completed=completed, mutation=mutation), self.assertRaises(ValueError):
                    verify(f, api.read, changed, completed=completed)

    def test_fixture_transport_only_fixed_numeric_artifact_and_bounded_process(self):
        with patch("atlas_cutoff_hosted_fixture.process_tree.run") as proc:
            for endpoint in ("https://example.com", "repos/foreign/repo/actions/artifacts/1/zip",
                             ROOT+"/artifacts/../zip", ROOT+"/artifacts/01/zip"):
                with self.assertRaises(ValueError):
                    download_fixture(endpoint)
            proc.assert_not_called()
            proc.return_value.returncode = 0
            proc.return_value.stdout = b"fixture"
            self.assertEqual(download_fixture(ROOT+"/artifacts/91/zip"), b"fixture")
            self.assertEqual(proc.call_args.args[0], ["gh","api","--hostname","github.com",ROOT+"/artifacts/91/zip"])
            self.assertEqual(proc.call_args.kwargs["stdout_limit"], 32*1024*1024)


if __name__ == "__main__":
    unittest.main()
