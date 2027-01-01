"""Unactivated exact-job upload marker and authenticated native evidence adapter."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
from io import BytesIO
import json
import re
from types import MappingProxyType

from atlas_cutoff_artifact import (positive, require, seal_artifact, verify_artifact_bytes)
from atlas_cutoff_zip import flat_zip, NAME, MAX_FILES
from atlas_release_admission import github_read
from atlas_release_archive import _strict_json
from atlas_release_cutoff import Evidence, read_json, validate_jobs, validate_run
from atlas_release_receipt import HEX64


@dataclass(frozen=True)
class JobEvidence:
    name: str
    # Independently reviewed marker-only step, immediately after the pinned
    # upload action. It prints that action's official ID and digest outputs.
    upload_step: int
    marker_step: int
    group: str
    sources: tuple[str, ...]


TRUSTED_EVIDENCE_ADAPTERS = MappingProxyType({})
MAX_LOG = 32 * 1024 * 1024
UTC = rb"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,9}))?Z"
TIMESTAMP = re.compile(rb"(" + UTC + rb") (.*)")
UTC_EXACT = re.compile(UTC)
MARKER = re.compile(rb"Atlas qualification artifact ID ([1-9][0-9]{0,19}) SHA-256 ([0-9a-f]{64})")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def instant(value):
    require(isinstance(value, bytes), "invalid official step time")
    parsed = UTC_EXACT.fullmatch(value)
    require(parsed is not None, "invalid official UTC precision or format")
    integral, fraction = parsed.groups()
    # datetime validates the calendar/seconds but must not round or truncate
    # the fraction: GitHub raw logs may carry nanosecond precision.
    return (datetime.fromisoformat(integral.decode("ascii") + "+00:00"),
            int((fraction or b"").ljust(9, b"0")))


def step_instant(value):
    require(isinstance(value, str), "invalid official step time")
    return instant(value.encode("ascii"))


def upload_marker(log, job, contract):
    require(isinstance(log, bytes) and 0 < len(log) <= MAX_LOG
            and positive(contract.upload_step) and positive(contract.marker_step)
            and isinstance(contract.group, str) and bool(contract.group),
            "invalid reviewed upload marker contract")
    steps = job["steps"]
    positions = {s["number"]: i for i, s in enumerate(steps)}
    require(contract.upload_step in positions and contract.marker_step in positions
            and positions[contract.marker_step] == positions[contract.upload_step] + 1,
            "missing adjacent successful upload and marker steps")
    upload, marker_step = (steps[positions[n]] for n in (contract.upload_step, contract.marker_step))
    require(all(s["status"] == "completed" and s["conclusion"] == "success" for s in (upload, marker_step)),
            "upload and marker steps did not succeed")
    start, end = step_instant(marker_step["started_at"]), step_instant(marker_step["completed_at"])
    # Official REST step boundaries are reported at whole-second resolution.
    # That completed_at second is a bucket, not a zero-nanosecond cutoff.
    # Preserve exact comparisons whenever a fractional boundary is supplied.
    coarse_end = "." not in marker_step["completed_at"]
    require(step_instant(upload["completed_at"]) <= start <= end, "invalid official upload step times")
    group = b"##[group]" + contract.group.encode("ascii")
    groups = 0
    marker_count = 0
    identity = None
    opened = False
    output = False
    previous = None
    records = BytesIO(log)
    # The official job-log endpoint may emit a single initial UTF-8 BOM.
    # No interior BOM, unframed continuation, or duplicate marker is accepted.
    bom = b"\xef\xbb\xbf"
    offset = len(bom) if log.startswith(bom) else 0
    require(log.find(bom, offset) == -1, "invalid authenticated log record timestamp (embedded BOM)")
    records.seek(offset)
    for line in records:
        record = line.removesuffix(b"\n").removesuffix(b"\r")
        if not record:
            continue
        # No unframed continuation has been qualified. An ambiguous or
        # malformed record could conceal a second group or marker.
        match = TIMESTAMP.fullmatch(record)
        require(match is not None, "invalid authenticated log record timestamp")
        time, _, _, message = match.groups()
        current = instant(time)
        require(previous is None or previous <= current, "nonchronological authenticated log")
        previous = current
        valid_time = start <= current and (
            current <= end or (coarse_end and current[0] == end[0]))
        if message == group:
            require(valid_time and not opened, "upload marker group outside reviewed step")
            groups += 1
            opened, output = True, False
        elif message.startswith(b"##[group]") or message.startswith(b"Post job cleanup."):
            opened = output = False
        elif message == b"##[endgroup]" and opened:
            require(valid_time, "upload marker group end outside reviewed step")
            opened, output = False, True
        elif message.startswith(b"Atlas qualification artifact ID "):
            hit = MARKER.fullmatch(message)
            require(hit is not None, "malformed authenticated artifact upload marker")
            marker_count += 1
            require(output and valid_time, "upload marker outside reviewed successful step")
            identity = (int(hit[1]), hit[2].decode("ascii"))
    require(groups == marker_count == 1 and identity is not None and not opened,
            "missing or ambiguous authenticated artifact upload marker")
    return identity


def raw_files(raw, target, run, job, contract):
    require(type(contract.sources) is tuple and 0 < len(contract.sources) < MAX_FILES
            and all(NAME.fullmatch(n) and n != "evidence.json" for n in contract.sources)
            and len(set(contract.sources)) == len(contract.sources), "invalid raw evidence file contract")
    files = flat_zip(raw, ("evidence.json", *contract.sources))
    header = _strict_json(files.pop("evidence.json"))
    expected = dict(schema=1, repository=target.repository, repository_id=target.repository_id,
                    branch=target.branch, source=target.source, workflow_id=run["workflow_id"],
                    run_id=run["id"], attempt=run["run_attempt"], job_id=job["id"],
                    files={n: digest(files[n]) for n in sorted(files)})
    # Canonical serialization distinguishes integer/float aliases and booleans.
    require(json.dumps(header, sort_keys=True) == json.dumps(expected, sort_keys=True),
            "raw evidence manifest identity or digest mismatch")
    return MappingProxyType(files)


def verify_native_evidence(target, qualification, run, jobs, contracts, domain, read=github_read,
                           download=None):
    """Produce synthetic-test Evidence, never activate a production provider.

    A future independent pinned registry must choose both the reviewed exact
    per-job contracts and domain adapter, which validates the raw native trace.
    Caller-supplied values here are only a test seam.
    """
    validate_run(run, target, qualification.workflow, target.branch, qualification.events)
    validate_jobs(jobs, qualification, run)
    require(run["status"] == "completed" and run["conclusion"] == "success"
            and type(contracts) is tuple and all(type(c) is JobEvidence for c in contracts)
            and len(contracts) == len(jobs) and {c.name for c in contracts} == {j["name"] for j in jobs}
            and download is not None, "missing reviewed evidence adapter contracts")
    receipts = []
    evidence = hashlib.sha256()
    for job in sorted(jobs, key=lambda j: j["id"]):
        contract = next(c for c in contracts if c.name == job["name"])
        artifact, domain_digest, log_digest = verify_job_evidence(
            target, qualification, run, job, contract, domain, read, download)
        evidence.update(bytes.fromhex(domain_digest))
        evidence.update(bytes.fromhex(artifact.sha256))
        evidence.update(bytes.fromhex(log_digest))
        receipts.append(artifact)
    require(len({a.id for a in receipts}) == len(receipts), "duplicate exact job artifact")
    return Evidence(evidence.hexdigest(), tuple(receipts))


def verify_job_evidence(target, qualification, run, job, contract, domain, read, download):
    """Shared per-job primitive; caller authenticates exact run/job first."""
    root = f"repos/{target.repository}/actions"
    # Official exact job log endpoint (not run-level logs, not an artifact
    # self-reported ID). No user-controlled URL or redirect destination.
    log = read(f"{root}/jobs/{job['id']}/logs", raw_log=True)
    identifier, marker_digest = upload_marker(log, job, contract)
    metadata = read_json(read, f"{root}/artifacts/{identifier}")
    seal_artifact(target, run, job, identifier, marker_digest, metadata)
    raw = download(f"{root}/artifacts/{identifier}/zip")
    artifact = verify_artifact_bytes(target, run, job, identifier, marker_digest, metadata, raw)
    files = raw_files(raw, target, run, job, contract)
    domain_digest = domain(target, qualification, run, job, files)
    require(isinstance(domain_digest, str) and HEX64.fullmatch(domain_digest),
            "native domain evidence unavailable")
    return artifact, domain_digest, digest(log)
