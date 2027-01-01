from copy import deepcopy
from dataclasses import replace
import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas_release_admission as provider
from atlas_release_admission import Policy, admit, admit_from_github, load_policy, reverify_admission

SHA, CHECKSUM = "a" * 40, "b" * 64
POLICY = Policy("ryancinsight/fixture", ".github/workflows/rust-release.yml", "1.95.0",
                "main", ("plan", "semver"), "plan", "release-qualified", "Publish registered versions with OIDC",
                "Run python3 -B scripts/publish_cpu.py")


class Admission(unittest.TestCase):
    def setUp(self):
        self.run = dict(repository={"full_name": POLICY.repository},
                        head_repository={"full_name": POLICY.repository}, event="push", path=POLICY.workflow,
                        head_branch=POLICY.branch, head_sha=SHA, id=1, run_attempt=2,
                        status="completed", conclusion="success")
        self.jobs = [
            dict(id=i, name=name, run_id=1, run_attempt=2, head_sha=SHA,
                 status="completed", conclusion="success", steps=[
                     {"name": POLICY.publish_step, "status": "completed", "conclusion": "success"}
                 ] if name == POLICY.publisher else [])
            for i, name in enumerate((*POLICY.qualification, POLICY.publisher), 3)
        ]
        self.qualifier_log = f"2026-12-30T05:59:58.000Z Verified Atlas release toolchain 1.95.0 SHA-256 {'d' * 64}\n".encode()
        self.marker = (self.qualifier_log.decode() + "2026-12-30T05:59:59.000Z rustc 1.95.0 (fixture)\n"
                       "2026-12-30T05:59:59.001Z cargo 1.95.0 (fixture)\n"
                       f"2026-12-30T06:00:00.000Z ##[group]{POLICY.receipt_group}\n"
                       "2026-12-30T06:00:00.001Z ##[endgroup]\n"
                       f"2026-12-30T06:00:00.002Z Verified spatial-0.2.1 at {SHA} with SHA-256 {CHECKSUM} (5 files)\n"
                       "2026-12-30T06:00:00.003Z Post job cleanup.\n").encode()

    def admit(self, log=None):
        return admit(POLICY, "spatial", "0.2.1", SHA, CHECKSUM, 1, 2,
                     self.run, self.jobs, self.qualifier_log, self.marker if log is None else log)

    def test_valid_exact_attempt(self):
        receipt = self.admit()
        self.assertEqual((receipt.source, receipt.checksum, receipt.run_id, receipt.attempt,
                          receipt.qualification_job, receipt.receipt_job), (SHA, CHECKSUM, 1, 2, 3, 5))
        self.assertEqual(len(receipt.evidence_sha256), 64)

    def test_no_success_on_failed_partial_or_wrong_attempt(self):
        for field, value in (("conclusion", "failure"), ("run_attempt", 3),
                             ("head_sha", "c" * 40), ("head_branch", "other"),
                             ("event", "pull_request"), ("head_repository", {"full_name": "foreign/fixture"})):
            old = self.run[field]
            self.run[field] = value
            with self.assertRaisesRegex(ValueError, "run identity"):
                self.admit()
            self.run[field] = old
        for job in self.jobs:
            job["conclusion"] = "skipped"
            with self.assertRaisesRegex(ValueError, "required job"):
                self.admit()
            job["conclusion"] = "success"
        self.jobs[-1]["steps"][0]["conclusion"] = "failure"
        with self.assertRaisesRegex(ValueError, "receipt-producing step"):
            self.admit()

    def test_missing_wrong_and_ambiguous_markers(self):
        for log in (self.marker.replace(b"Verified ", b"Missing "), self.marker + self.marker, self.marker.replace(b"0.2.1", b"0.2.2"),
                    self.marker.replace(CHECKSUM.encode(), b"c" * 64),
                    self.marker.replace(POLICY.receipt_group.encode(), b"UNKNOWN STEP")):
            with self.assertRaisesRegex(ValueError, "verification marker"):
                self.admit(log)

    def test_marker_outside_verified_output_does_not_authorize(self):
        lines = self.marker.splitlines(keepends=True)
        prefix = lines[0] + lines[1] + lines[2]
        for log in (prefix + lines[5] + lines[3] + lines[4] + lines[6],
                    prefix + lines[3] + lines[5] + lines[4] + lines[6],
                    prefix + lines[3] + lines[4] + lines[6] + lines[5]):
            with self.assertRaisesRegex(ValueError, "verification marker"):
                self.admit(log)

    def test_official_attempt_path_and_complete_pagination(self):
        seen = []
        def read(endpoint, **options):
            seen.append((endpoint, options))
            if endpoint.endswith("/attempts/2"):
                return json.dumps(self.run).encode()
            if options.get("pages"):
                return json.dumps([{"total_count": 3, "jobs": self.jobs[:1]},
                                   {"total_count": 3, "jobs": self.jobs[1:]}]).encode()
            if endpoint.endswith("/jobs/3/logs") and options.get("raw_log"):
                return self.qualifier_log
            if endpoint.endswith("/jobs/5/logs") and options.get("raw_log"):
                return self.marker
            raise AssertionError(endpoint)
        r = admit_from_github(POLICY, "spatial", "0.2.1", SHA, CHECKSUM, 1, 2, read)
        self.assertEqual(r, self.admit())
        self.assertEqual(len(seen), 4)

        def missing(endpoint, **options):
            if options.get("pages"):
                return json.dumps([{"total_count": 3, "jobs": self.jobs[:1]}]).encode()
            return read(endpoint, **options)
        with self.assertRaisesRegex(ValueError, "incomplete qualification"):
            admit_from_github(POLICY, "spatial", "0.2.1", SHA, CHECKSUM, 1, 2, missing)

    def test_forged_ledger_evidence_hash_is_not_admission_proof(self):
        def read(endpoint, **options):
            if endpoint.endswith("/attempts/2"):
                return json.dumps(self.run).encode()
            if options.get("pages"):
                return json.dumps([{"total_count": len(self.jobs), "jobs": self.jobs}]).encode()
            if endpoint.endswith("/jobs/3/logs"):
                return self.qualifier_log
            if endpoint.endswith("/jobs/5/logs"):
                return self.marker
            raise AssertionError(endpoint)
        actual = self.admit()
        with self.assertRaisesRegex(ValueError, "no independently trusted"):
            reverify_admission(actual, read)
        key = (actual.repository, actual.source, actual.workflow)
        with patch.object(provider, "TRUSTED_HISTORICAL_POLICIES", {key: POLICY}):
            self.assertEqual(load_policy(actual), POLICY)
            self.assertEqual(reverify_admission(actual, read), actual)
            forged = replace(actual, evidence_sha256="f" * 64).validate()
            with self.assertRaisesRegex(ValueError, "independently verified official admission"):
                reverify_admission(forged, read)
            def expired(*_args, **_options):
                raise ValueError("GitHub qualification evidence unavailable")
            with self.assertRaisesRegex(ValueError, "unavailable"):
                reverify_admission(actual, expired)
            self.jobs[1]["conclusion"] = "skipped"
            # Even a policy proposal dropping the skipped gate cannot use or
            # ignore the extra official job under the provider's required list.
            narrowed = replace(POLICY, qualification=("plan",))
            with self.assertRaisesRegex(ValueError, "required job"):
                admit(narrowed, "spatial", "0.2.1", SHA, CHECKSUM, 1, 2,
                      self.run, self.jobs, self.qualifier_log, self.marker)
            with self.assertRaisesRegex(ValueError, "required job"):
                reverify_admission(actual, read)
            # Even a forged ledger whose digest was recomputed over shortened
            # official evidence cannot select a replacement policy.
            missing_gate = self.jobs.pop(1)
            weak = admit(narrowed, "spatial", "0.2.1", SHA, CHECKSUM, 1, 2,
                         self.run, self.jobs, self.qualifier_log, self.marker)
            self.jobs.insert(1, missing_gate)
            with self.assertRaisesRegex(ValueError, "required job"):
                reverify_admission(weak, read)

    def test_exact_reviewed_skip_exception(self):
        extra = {**self.jobs[0], "name": "optional", "id": 42, "conclusion": "skipped"}
        self.jobs.append(extra)
        reviewed = replace(POLICY, skipped_jobs=("optional",))
        with self.assertRaisesRegex(ValueError, "required job"):
            self.admit()
        receipt = admit(reviewed, "spatial", "0.2.1", SHA, CHECKSUM, 1, 2,
                        self.run, self.jobs, self.qualifier_log, self.marker)
        self.assertIsNotNone(receipt)
        extra["conclusion"] = "failure"
        with self.assertRaisesRegex(ValueError, "reviewed skipped"):
            admit(reviewed, "spatial", "0.2.1", SHA, CHECKSUM, 1, 2,
                  self.run, self.jobs, self.qualifier_log, self.marker)

    def test_qualifier_and_publisher_must_match_actual_toolchains(self):
        for log in (self.qualifier_log.replace(b"1.95.0", b"1.97.0"),
                    self.qualifier_log.replace(b"d" * 64, b"e" * 64), b""):
            self.qualifier_log = log
            with self.assertRaisesRegex(ValueError, "toolchain identit|identities differ"):
                self.admit()
            self.qualifier_log = f"2026-12-30T05:59:58.000Z Verified Atlas release toolchain 1.95.0 SHA-256 {'d' * 64}\n".encode()

    def test_duplicate_or_absent_gate_job(self):
        self.jobs.append(deepcopy(self.jobs[0]))
        with self.assertRaisesRegex(ValueError, "ambiguous required job"):
            self.admit()
        self.jobs = self.jobs[1:-1]
        with self.assertRaisesRegex(ValueError, "required job"):
            self.admit()


if __name__ == "__main__":
    unittest.main()
