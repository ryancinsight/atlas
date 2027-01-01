"""Synthetic immutable native role and independently rehashed-byte controls."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas_cutoff_evidence import JobEvidence, verify_native_evidence
from atlas_cutoff_zip import MAX_FILES
from atlas_native_domain import (Binary, Binding, Inputs, NativeJob, Observation,
    ObservedRole, RehashedBytes, Role, fixture_domain_digest)
from test_atlas_cutoff_evidence import log_bytes, mode_fixture, zip_bytes
from test_atlas_release_cutoff import ROOT, SHA, TARGET


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixture():
    api, qualification, job, header, _, _ = mode_fixture()
    inputs = Inputs("1"*40, "2"*40, "3"*40, *("4"*64 for _ in range(5)))
    binary = Binary("wgpu::contracts", "wgpu", "test", "listed", "5"*40, ("default", "sparse"))
    full = Role("wgpu-default", "x86_64-unknown-linux-gnu", "Vulkan",
                ("nextest", "run", "--target", "x86_64-unknown-linux-gnu"),
                (binary,), ((binary.name, "aggregate", False, ""),
                            (binary.name, "isolated_qr", True, "ignored")),
                ("f64::dot", "qr::reference"), (("f64::dot", True, True, "numeric_complete"),))
    isolated = replace(full, name="qr-isolated", selector=(*full.selector, "--run-ignored", "only"),
                       cases=((binary.name, "aggregate", False, "ignored"),
                              (binary.name, "isolated_qr", True, "")), inner=(), capabilities=())
    policy = NativeJob(TARGET.repository_id, SHA, qualification.workflow.id, job["name"], inputs,
                       (full, isolated))
    files = {"domain.json": b"synthetic normalized domain fixture"}
    payloads = {}
    observations = []
    for i, role in enumerate(policy.roles, 1):
        list_bytes = ("synthetic list " + role.name).encode()
        trace_bytes = ("synthetic trace " + role.name).encode()
        files[role.name+"-list.json"] = list_bytes
        files[role.name+"-trace.log"] = trace_bytes
        raw = ("synthetic executable bytes for " + role.name).encode()
        payloads[role.name] = raw
        bindings = (Binding(binary.name, digest(raw), digest(raw), (1, i), (1, i), len(raw)),)
        observations.append(ObservedRole(role, digest(list_bytes), digest(trace_bytes), bindings))
    observed = Observation(TARGET.repository_id, SHA, qualification.workflow.id, 21, 1,
                           job["id"], inputs, tuple(observations))
    return api, qualification, job, header, policy, observed, files, payloads


class NativeDomainControls(unittest.TestCase):
    def setUp(self):
        self.api, self.q, self.job, self.header, self.policy, self.observed, self.files, self.payloads = fixture()

    def rehash(self, request):
        return RehashedBytes(request, self.payloads[request.role])

    def verify(self, *, policy=None, observed=None, files=None, run=None, job=None,
               read_binary="fixture"):
        callback = self.rehash if read_binary == "fixture" else read_binary
        return fixture_domain_digest(TARGET, self.q, run or self.api.runs[21], job or self.job,
                                     self.files if files is None else files,
                                     self.policy if policy is None else policy,
                                     lambda _: self.observed if observed is None else observed,
                                     callback)

    def test_exact_synthetic_and_missing_independent_binary_hold(self):
        self.assertEqual(len(self.verify()), 64)
        with self.assertRaisesRegex(ValueError, "HOLD"):
            self.verify(read_binary=None)
        with self.assertRaisesRegex(ValueError, "HOLD"):
            self.verify(read_binary=lambda _: None)
        # Candidate cannot supply only its own declared digest, even if the
        # digest is accurate and all other facts are identical.
        with self.assertRaisesRegex(ValueError, "HOLD"):
            self.verify(read_binary=lambda r: r.digest)

    def test_policy_and_observed_source_workflow_role_scope(self):
        observed = self.observed
        for changed in (replace(observed, repository_id=float(observed.repository_id)),
                        replace(observed, attempt=True), replace(observed, run_id=22),
                        replace(observed, workflow_id=99), replace(observed, source="f"*40),
                        replace(observed, inputs=replace(observed.inputs, provider="f"*40)),
                        replace(observed, inputs=replace(observed.inputs, tree="f"*40)),
                        replace(observed, inputs=replace(observed.inputs, workflow_blob="f"*40)),
                        replace(observed, inputs=replace(observed.inputs, toolchain_sha256="f"*64)),
                        replace(observed, inputs=replace(observed.inputs, lock_sha256="f"*64)),
                        replace(observed, inputs=replace(observed.inputs, parser_sha256="f"*64)),
                        replace(observed, roles=observed.roles[::-1]),
                        replace(observed, roles=observed.roles[:1])):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.verify(observed=changed)
        for changed in (replace(self.policy, source="f"*40), replace(self.policy, workflow_id=99),
                        replace(self.policy, repository_id=float(self.policy.repository_id)),
                        replace(self.policy, name="foreign job")):
            with self.assertRaises(ValueError):
                self.verify(policy=changed)

    def test_wrong_list_names_features_and_explicit_capability_reject(self):
        o = self.observed.roles[0]
        p = o.projection
        binary = p.binaries[0]
        for changed in (
                replace(p, host="aarch64-apple-darwin"), replace(p, backend="Metal"),
                replace(p, selector=(*p.selector, "--no-default-features")),
                replace(p, binaries=(replace(binary, features=()),)),
                replace(p, binaries=(replace(binary, status="skipped"),)),
                replace(p, binaries=(replace(binary, source_blob="f"*40),)),
                replace(p, cases=((binary.name, "foreign", False, ""), p.cases[1])),
                replace(p, cases=(p.cases[0], (binary.name, "isolated_qr", True, "expression"))),
                replace(p, cases=(p.cases[0], (binary.name, "isolated_qr", 1, "ignored"))),
                replace(p, cases=list(p.cases)), replace(p, inner=p.inner[::-1]),
                replace(p, capabilities=(("f64::dot", True, False, "feature_unavailable"),)),
                replace(p, capabilities=(("f64::dot", False, False, "feature_unavailable"),)),
                replace(p, capabilities=())):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.verify(observed=replace(self.observed, roles=(
                    replace(o, projection=changed), self.observed.roles[1])))

    def test_policy_roles_must_be_single_backend_distinct_nonempty_and_bounded(self):
        full, isolated = self.policy.roles
        for roles in (
                (full, replace(isolated, host="aarch64-apple-darwin", backend="Metal")),
                (replace(full, cases=tuple((*case[:3], "ignored") for case in full.cases)), isolated),
                (full, replace(isolated, selector=full.selector)),
                tuple(replace(full, name=f"role-{i}", selector=(*full.selector, f"role-{i}"))
                      for i in range((MAX_FILES - 2) // 2 + 1))):
            # Match the candidate projection and every artifact/binary identity
            # to the invalid policy, so unrelated mismatch checks cannot mask it.
            observed, files, payloads = [], {"domain.json": b"synthetic domain"}, {}
            for i, role in enumerate(roles, 1):
                listing, trace, raw = (f"{label}-{i}".encode() for label in ("list", "trace", "exe"))
                files[role.name + "-list.json"] = listing
                files[role.name + "-trace.log"] = trace
                payloads[role.name] = raw
                bindings = (Binding(role.binaries[0].name, digest(raw), digest(raw),
                                    (1, i), (1, i), len(raw)),)
                observed.append(ObservedRole(role, digest(listing), digest(trace), bindings))
            with self.subTest(roles=tuple(r.name for r in roles)), self.assertRaisesRegex(
                    ValueError, "reviewed (native|named test)"):
                self.verify(policy=replace(self.policy, roles=roles),
                            observed=replace(self.observed, roles=tuple(observed)), files=files,
                            read_binary=lambda r: RehashedBytes(r, payloads[r.role]))

    def test_wrong_raw_files_and_before_after_binary_bindings(self):
        for changed in ({**self.files, "unexpected.log": b"x"},
                        {k:v for k,v in self.files.items() if k != "domain.json"},
                        {**self.files, "wgpu-default-trace.log": b"foreign trace"},
                        {**self.files, "wgpu-default-list.json": b"foreign list"}):
            with self.assertRaises(ValueError):
                self.verify(files=changed)
        role = self.observed.roles[0]
        binding = role.bindings[0]
        for changed in (replace(binding, after="a"*64),
                        replace(binding, after_identity=(1, 99)),
                        replace(binding, before_identity=(1.0, 1)),
                        replace(binding, name="foreign::binary"),
                        replace(binding, size=True),
                        replace(binding, size=1)):
            with self.assertRaises(ValueError):
                self.verify(observed=replace(self.observed, roles=(
                    replace(role, bindings=(changed,)), self.observed.roles[1])))
        other = self.observed.roles[1]
        with self.assertRaises(ValueError):
            self.verify(observed=replace(self.observed, roles=(
                role, replace(other, bindings=(replace(other.bindings[0],
                    before_identity=binding.before_identity, after_identity=binding.after_identity),)))))

    def test_independent_binary_provider_must_bind_exact_bytes_and_identity(self):
        for change in (
                lambda r: RehashedBytes(replace(r, role="foreign"), self.payloads[r.role]),
                lambda r: RehashedBytes(replace(r, run_id=22), self.payloads[r.role]),
                lambda r: RehashedBytes(replace(r, attempt=2), self.payloads[r.role]),
                lambda r: RehashedBytes(replace(r, job_id=999), self.payloads[r.role]),
                lambda r: RehashedBytes(replace(r, identity=(1, 999)), self.payloads[r.role]),
                lambda r: RehashedBytes(r, b"z"*r.size),
                lambda r: RehashedBytes(r, self.payloads[r.role] + b"x")):
            with self.assertRaisesRegex(ValueError, "HOLD"):
                self.verify(read_binary=change)

    def test_official_run_job_attempt_and_step_scope(self):
        run = self.api.runs[21]
        for changed in ({**run, "event":"pull_request"}, {**run, "head_sha":"f"*40},
                        {**run, "conclusion":"failure"}, {**run, "run_attempt":True},
                        {**run, "workflow_id":99}):
            with self.assertRaises(ValueError):
                self.verify(run=changed)
        for changed in ({**self.job, "name":"foreign"}, {**self.job, "run_id":22},
                        {**self.job, "id":True}, {**self.job, "run_attempt":2},
                        {**self.job, "conclusion":"skipped"}):
            with self.assertRaises(ValueError):
                self.verify(job=changed)
        changed = deepcopy(self.job)
        changed["steps"][0]["conclusion"] = "skipped"
        with self.assertRaises(ValueError):
            self.verify(job=changed)

    def test_existing_exact_job_marker_and_artifact_adapter_remain_required(self):
        header={**self.header, "files": {k:digest(v) for k,v in self.files.items()}}
        archive=zip_bytes([("evidence.json", json.dumps(header).encode()), *self.files.items()])
        sha=digest(archive)
        self.api.artifacts[91].update(digest="sha256:"+sha, size_in_bytes=len(archive))
        marker=log_bytes(91, sha)
        contract=JobEvidence(self.job["name"], 3, 4, "Run pinned marker command", tuple(self.files))
        endpoint=ROOT+"/actions/jobs/101/logs"
        def read(path, **options):
            if path==endpoint:
                return marker
            return self.api.read(path, **options)
        def domain(target, qualification, run, job, files):
            return fixture_domain_digest(target, qualification, run, job, files,
                                         self.policy, lambda _:self.observed, self.rehash)
        run=self.api.runs[21]
        download=lambda _:archive
        evidence=verify_native_evidence(TARGET,self.q,run,[self.job],(contract,),domain,read,download)
        self.assertEqual(evidence.artifacts[0].id,91)
        marker=b"not an authenticated marker"
        with self.assertRaises(ValueError):
            verify_native_evidence(TARGET,self.q,run,[self.job],(contract,),domain,read,download)


if __name__ == "__main__":
    unittest.main()
