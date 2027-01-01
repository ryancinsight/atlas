"""Independent synthetic upload, ZIP and raw domain adapter controls."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import hashlib
import json
from pathlib import Path
import stat
import struct
import sys
import unittest
import warnings
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas_cutoff_evidence import JobEvidence, upload_marker, raw_files, verify_native_evidence
from atlas_cutoff_zip import flat_zip
from atlas_release_cutoff import Job, snapshot
from test_atlas_release_cutoff import API, NATIVE, POLICY, TARGET, INVOCATION, ROOT, SHA, REPO_ID

GROUP = "Run pinned marker command"
CONTRACT = JobEvidence("Software adapter", 3, 4, GROUP, ("wgpu-default.log",))
PAYLOAD = b"synthetic trace, not a native execution\n"


def stamp(message, time="00:00:04.100"):
    return f"2027-01-01T{time}Z {message}\n".encode()


def log_bytes(identifier, digest):
    return (stamp("##[group]" + GROUP) + stamp("command prints outputs") + stamp("##[endgroup]")
            + stamp(f"Atlas qualification artifact ID {identifier} SHA-256 {digest}"))


def zip_bytes(files, method=ZIP_DEFLATED):
    output = BytesIO()
    with ZipFile(output, "w", compression=method) as archive:
        for name, data in files:
            archive.writestr(name, data)
    return output.getvalue()


def mode_fixture():
    api = API()
    q = NATIVE[0]
    p = q.jobs[0]
    steps = (*p.steps[:3], (4, "Record Atlas qualification upload", "success"), p.steps[-1])
    q = replace(q, jobs=(Job(p.name, steps),))
    api.jobs[21] = api.job(q, 21, 101)
    job = api.jobs[21][0]
    for s in job["steps"]:
        n = s["number"]
        s.update(started_at=f"2027-01-01T00:00:{n:02}Z",
                 completed_at=f"2027-01-01T00:00:{n:02}Z" if n != 4 else "2027-01-01T00:00:05Z")
    header = dict(schema=1, repository=TARGET.repository, repository_id=REPO_ID, branch="master",
                  source=SHA, workflow_id=12, run_id=21, attempt=1, job_id=101,
                  files={"wgpu-default.log": hashlib.sha256(PAYLOAD).hexdigest()})
    raw = zip_bytes([("evidence.json", json.dumps(header).encode()), ("wgpu-default.log", PAYLOAD)])
    digest = hashlib.sha256(raw).hexdigest()
    api.artifacts[91].update(digest="sha256:" + digest, size_in_bytes=len(raw))
    return api, q, job, header, raw, log_bytes(91, digest)


class EvidenceControls(unittest.TestCase):
    def test_marker_exact_job_time_group_and_adjacency(self):
        api, q, job, _, raw, log = mode_fixture()
        self.assertEqual(upload_marker(log, job, CONTRACT), (91, hashlib.sha256(raw).hexdigest()))
        for altered in (b"", log + log, log.replace(b"##[endgroup]", b"##[group]other"),
                        log.replace(GROUP.encode(), b"Run another step"),
                        log.replace(b"00:00:04", b"00:00:06"),
                        log.replace(b"ID 91", b"ID 091"), log.replace(b"SHA-256", b"hash"),
                        log + stamp("Atlas qualification artifact ID 91 SHA-256 " + "c"*64, "00:00:08")):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                upload_marker(altered, job, CONTRACT)
        for field, value in (("conclusion", "skipped"), ("status", "queued"), ("number", 5)):
            mutated = deepcopy(job)
            mutated["steps"][3][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                upload_marker(log, mutated, CONTRACT)

    def test_official_initial_bom_and_whole_second_rest_marker_bucket(self):
        _, _, job, _, raw, _ = mode_fixture()
        # Actual hosted source returned one BOM; REST marker step starts and
        # completes in the same whole second while log output has nanoseconds.
        job["steps"][3].update(started_at="2027-01-01T00:00:04Z",
                               completed_at="2027-01-01T00:00:04Z")
        marker = "Atlas qualification artifact ID 91 SHA-256 " + hashlib.sha256(raw).hexdigest()
        initial = b"\xef\xbb\xbf" + stamp("##[group]" + GROUP, "00:00:04.0601773")
        prefix = initial + stamp("##[endgroup]", "00:00:04.0603351")
        exact = prefix + stamp(marker, "00:00:04.999999999")
        self.assertEqual(upload_marker(exact, job, CONTRACT)[0], 91)
        with self.assertRaisesRegex(ValueError, "outside reviewed"):
            upload_marker(prefix + stamp(marker, "00:00:05"), job, CONTRACT)
        for malformed in (b"\xef\xbb\xbf" + exact, exact + b"\xef\xbb\xbf" + stamp(marker),
                          exact + stamp("message\ufeffhidden", "00:00:05")):
            with self.assertRaisesRegex(ValueError, "record timestamp"):
                upload_marker(malformed, job, CONTRACT)
        # An explicitly fractional REST bound remains exact, even .000Z.
        job["steps"][3]["completed_at"] = "2027-01-01T00:00:04.000Z"
        with self.assertRaisesRegex(ValueError, "outside reviewed"):
            upload_marker(exact, job, CONTRACT)

    def test_malformed_or_unframed_duplicate_cannot_be_ignored(self):
        _, _, job, _, raw, log = mode_fixture()
        marker = "Atlas qualification artifact ID 91 SHA-256 " + hashlib.sha256(raw).hexdigest()
        for suffix in (
                marker.encode() + b"\n",
                stamp(marker, "00:00:04.1234567890"),
                stamp("##[group]" + GROUP, "00:00:04.x"),
                ("##[group]" + GROUP + "\n").encode(),
                b"##[endgroup]\n",
                b"unqualified multiline continuation\n"):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, "record timestamp"):
                upload_marker(log + suffix, job, CONTRACT)
        with self.assertRaisesRegex(ValueError, "malformed authenticated"):
            upload_marker(log + stamp(marker.replace("ID 91", "ID 091")), job, CONTRACT)
        self.assertEqual(upload_marker(log + b"\r\n", job, CONTRACT)[0], 91)

    def test_chronological_group_and_exact_nanosecond_step_times(self):
        _, _, job, _, raw, _ = mode_fixture()
        message = "Atlas qualification artifact ID 91 SHA-256 " + hashlib.sha256(raw).hexdigest()
        reversed_log = (stamp("##[group]" + GROUP, "00:00:04.900")
                        + stamp("##[endgroup]", "00:00:04.950")
                        + stamp(message, "00:00:04.100"))
        with self.assertRaisesRegex(ValueError, "nonchronological"):
            upload_marker(reversed_log, job, CONTRACT)
        job["steps"][3]["completed_at"] = "2027-01-01T00:00:04.100000000Z"
        prefix = (stamp("##[group]" + GROUP, "00:00:04.099999998")
                  + stamp("##[endgroup]", "00:00:04.099999999"))
        self.assertEqual(upload_marker(prefix + stamp(message, "00:00:04.100000000"),
                                       job, CONTRACT)[0], 91)
        with self.assertRaisesRegex(ValueError, "outside reviewed"):
            upload_marker(prefix + stamp(message, "00:00:04.100000999"), job, CONTRACT)
        job["steps"][3]["completed_at"] = "2027-01-01 00:00:04.1Z"
        with self.assertRaisesRegex(ValueError, "invalid official"):
            upload_marker(prefix + stamp(message, "00:00:04.100000000"), job, CONTRACT)

    def test_strict_zip_and_raw_identity(self):
        api, q, job, header, raw, _ = mode_fixture()
        self.assertEqual(dict(raw_files(raw, TARGET, api.runs[21], job, CONTRACT)),
                         {"wgpu-default.log": PAYLOAD})
        for key, value in (("repository_id", float(REPO_ID)), ("attempt", 1.0),
                           ("job_id", True), ("source", "f"*40), ("schema", 2),
                           ("files", {"wgpu-default.log": "f"*64})):
            changed = zip_bytes([("evidence.json", json.dumps({**header, key: value}).encode()),
                                 ("wgpu-default.log", PAYLOAD)])
            with self.subTest(key=key), self.assertRaises(ValueError):
                raw_files(changed, TARGET, api.runs[21], job, CONTRACT)
        self.assertEqual(flat_zip(zip_bytes([("a.log", b"abc")], ZIP_STORED), ("a.log",)),
                         {"a.log": b"abc"})

    def test_zip_rejects_unexpected_alias_traversal_duplicate_and_hidden_metadata(self):
        for name in ("../a.log", "A.log", "a.log/../a.log", "a.log\\x", "a.log\x00evil"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                # zipfile truncates NUL on write; mutate the raw name separately below.
                if "\x00" in name:
                    raw = zip_bytes([("a.logXevil", b"x")]).replace(b"a.logXevil", b"a.log\x00evil")
                else:
                    raw = zip_bytes([(name,b"x")])
                flat_zip(raw, ("a.log",))
        with self.assertRaises(ValueError):
            flat_zip(zip_bytes([("a.log", b"x"), ("b.log", b"y")]), ("a.log",))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            duplicate = zip_bytes([("a.log", b"x"), ("a.log", b"y")])
        with self.assertRaises(ValueError):
            flat_zip(duplicate, ("a.log", "b.log"))
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            link = ZipInfo("a.log")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, b"target")
        with self.assertRaises(ValueError):
            flat_zip(output.getvalue(), ("a.log",))
        raw = zip_bytes([("a.log", b"test")], ZIP_STORED)
        for malformed in (b"prefix" + raw, raw + b"trailer", raw[:-1],
                          raw.replace(b"a.log",b"b.log",1),
                          raw.replace(b"test",b"tent",1)):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                flat_zip(malformed, ("a.log",))

    def test_underreported_eocd_cannot_materialize_unbounded_catalogue(self):
        entries = [("a.log", b"x")] + [(f"other-{i:05}.log", b"x") for i in range(9999)]
        raw = bytearray(zip_bytes(entries, ZIP_STORED))
        # EOCD says one entry, but actual central records number 10,000.
        struct.pack_into("<HH", raw, len(raw) - 22 + 8, 1, 1)
        with patch("atlas_cutoff_zip.ZipFile", side_effect=AssertionError("catalogue allocated")) as parser:
            with self.assertRaisesRegex(ValueError, "hidden central"):
                flat_zip(bytes(raw), ("a.log",))
            parser.assert_not_called()

    def test_signed_descriptor_and_corrupted_deflate(self):
        class Unseekable(BytesIO):
            def seekable(self):
                return False
            def seek(self, *_):
                raise OSError("unseekable")
        output = Unseekable()
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("a.log", b"x"*128)
        raw = output.getvalue()
        self.assertEqual(flat_zip(raw, ("a.log",)), {"a.log": b"x"*128})
        red = raw.replace(b"PK\x07\x08", b"BAD!", 1)
        with self.assertRaises(ValueError):
            flat_zip(red, ("a.log",))

    def test_upload_adapter_exact_endpoint_header_and_domain_integration(self):
        api, q, job, _, raw, log = mode_fixture()
        called = []
        def read(path, **options):
            called.append(path)
            if path == ROOT + "/actions/jobs/101/logs":
                self.assertEqual(options, {"raw_log": True})
                return log
            return api.read(path, **options)
        def download(path):
            called.append(path)
            self.assertEqual(path, ROOT + "/actions/artifacts/91/zip")
            return raw
        def domain(t, lane, run, actual_job, files):
            self.assertEqual((t, lane, actual_job["id"]), (TARGET, q, job["id"]))
            self.assertEqual(files["wgpu-default.log"], PAYLOAD)
            return "b"*64
        def adapter(t, lane, run, jobs):
            return verify_native_evidence(t,lane,run,jobs,(CONTRACT,),domain,read,download)
        policy = replace(POLICY, qualifications=(q,))
        cutoff = snapshot(policy, INVOCATION, adapter, read)
        self.assertEqual(cutoff.witnesses[0].artifacts[0].id, 91)
        self.assertEqual(called.count(ROOT+"/actions/jobs/101/logs"), 1)
        self.assertEqual(called.count(ROOT+"/actions/artifacts/91"), 2)
        self.assertEqual(called.count(ROOT+"/actions/artifacts/91/zip"), 1)
        with self.assertRaises(ValueError):
            verify_native_evidence(TARGET,q,api.runs[21],[job],(CONTRACT,),
                                   lambda *_:None,read,download)
        api.artifacts[91]["expired"] = True
        called.clear()
        with self.assertRaises(ValueError):
            snapshot(policy, INVOCATION, adapter, read)
        self.assertNotIn(ROOT+"/actions/artifacts/91/zip", called)


if __name__ == "__main__":
    unittest.main()
