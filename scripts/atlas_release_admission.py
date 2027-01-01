"""Check qualification and receipt evidence before proposing ledger admission.

Production reuse selects an independently reviewed, provider-owned historical policy.
This code does not commit, publish, or edit a receipt ledger.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass
from types import MappingProxyType

from atlas_release_receipt import Receipt
from atlas_release_archive import _strict_json


@dataclass(frozen=True)
class Policy:
    repository: str
    workflow: str
    toolchain: str
    branch: str
    # Exact successful qualifying jobs (e.g. plan and SemVer), plus the upload
    # job and its receipt-producing step.
    qualification: tuple[str, ...]
    packaging_qualifier: str
    publisher: str
    publish_step: str
    receipt_group: str
    events: tuple[str, ...] = ("push", "schedule", "release")
    # Explicit, reviewed skipped jobs for this exact historical source/event.
    skipped_jobs: tuple[str, ...] = ()


def exact_jobs(run, jobs, policy: Policy, source, run_id, attempt):
    """Bind all gate and upload evidence to one completed successful attempt."""
    if (run.get("repository", {}).get("full_name") != policy.repository
            or run.get("head_repository", {}).get("full_name") != policy.repository
            or run.get("event") not in policy.events
            or run.get("path") != policy.workflow
            or run.get("head_branch") != policy.branch
            or run.get("head_sha") != source
            or type(run.get("id")) is not int or type(run.get("run_attempt")) is not int
            or run.get("id") != run_id or run.get("run_attempt") != attempt
            or run.get("status") != "completed" or run.get("conclusion") != "success"):
        raise ValueError("qualification run identity or status mismatch")
    if (not policy.qualification
            or len(set(policy.qualification)) != len(policy.qualification)
            or policy.publisher in policy.qualification
            or policy.packaging_qualifier not in policy.qualification):
        raise ValueError("invalid reviewed job policy")
    expected = (*policy.qualification, policy.publisher)
    skipped = policy.skipped_jobs
    declared = (*expected, *skipped)
    if (len(set(declared)) != len(declared)
            or sorted(job.get("name", "") for job in jobs) != sorted(declared)):
        raise ValueError("missing or ambiguous required job / unexpected official job inventory")
    for job in jobs:
        if job["name"] in skipped and (
                type(job.get("id")) is not int or job["id"] <= 0
                or type(job.get("run_id")) is not int or type(job.get("run_attempt")) is not int
                or job.get("run_id") != run_id or job.get("run_attempt") != attempt
                or job.get("head_sha") != source or job.get("status") != "completed"
                or job.get("conclusion") != "skipped"):
            raise ValueError("reviewed skipped job did not match exact attempt")
    if len({job.get("id") for job in jobs}) != len(jobs):
        raise ValueError("ambiguous official job IDs")
    admitted = []
    for name in expected:
        matches = [job for job in jobs if job.get("name") == name]
        if len(matches) != 1:
            raise ValueError(f"missing or ambiguous required job: {name}")
        job = matches[0]
        if (type(job.get("id")) is not int or job["id"] <= 0
                or type(job.get("run_id")) is not int or type(job.get("run_attempt")) is not int
                or job.get("run_id") != run_id or job.get("run_attempt") != attempt
                or job.get("head_sha") != source or job.get("status") != "completed"
                or job.get("conclusion") != "success"):
            raise ValueError(f"required job not successful at exact attempt: {name}")
        admitted.append(job)
    if len({job.get("id") for job in admitted}) != len(admitted):
        raise ValueError("ambiguous required job IDs")
    steps = [step for step in admitted[-1].get("steps", [])
             if step.get("name") == policy.publish_step]
    if (len(steps) != 1 or steps[0].get("status") != "completed"
            or steps[0].get("conclusion") != "success"):
        raise ValueError("package receipt-producing step did not succeed")
    return admitted


def admit(policy: Policy, name: str, version: str, source: str, checksum: str,
          run_id: int, attempt: int, run, jobs, qualifier_log: bytes, receipt_log: bytes) -> Receipt:
    """Produce a proposed receipt only for an exact successful archive marker."""
    matched = exact_jobs(run, jobs, policy, source, run_id, attempt)
    # Use the raw official job log, not gh's inferred UNKNOWN STEP display.
    # The reviewed policy binds the exact workflow command group to the
    # successful step above. Cargo output must contain the exact receipt once.
    if len(receipt_log) > 32 * 1024 * 1024:
        raise ValueError("qualification log exceeds receipt budget")
    timestamp = rb"[0-9T:.Z-]+ "
    group = re.compile(timestamp + rb"##\[group\]" + re.escape(policy.receipt_group.encode()) + rb"\r?\n?\Z")
    marker = re.compile(timestamp + rb"Verified "
        + re.escape(f"{name}-{version} at {source} with SHA-256 {checksum}".encode())
        + rb"(?: \([0-9]+ files\))?\r?\n?\Z")
    groups = hits = 0
    output = False
    awaiting_group_end = False
    for line in io.BytesIO(receipt_log):
        if group.fullmatch(line):
            groups += 1
            awaiting_group_end = True
            output = False
        elif awaiting_group_end and re.fullmatch(timestamp + rb"##\[endgroup\]\r?\n?\Z", line):
            awaiting_group_end = False
            output = True
        elif output and (re.match(timestamp + rb"##\[group\]", line)
                         or re.match(timestamp + rb"Post job cleanup\.", line)):
            output = False
        elif output and marker.fullmatch(line):
            hits += 1
    for program in ("rustc", "cargo"):
        version_line = re.compile(timestamp + re.escape(f"{program} {policy.toolchain} ".encode()))
        if not any(version_line.match(line) for line in io.BytesIO(receipt_log)):
            raise ValueError("missing exact publisher toolchain evidence")
    if groups != 1 or hits != 1 or awaiting_group_end:
        raise ValueError("missing or ambiguous package-specific verification marker")
    # The fingerprint from the exact qualifying plan must match the publisher
    # fingerprint (which is checked against the plan's exported identity in CI).
    def verified_identity(log):
        if len(log) > 32 * 1024 * 1024:
            raise ValueError("qualification log exceeds receipt budget")
        pattern = re.compile(timestamp + rb"Verified Atlas release toolchain "
            + re.escape(policy.toolchain.encode()) + rb"(?:-[A-Za-z0-9_-]+)? SHA-256 ([0-9a-f]{64})\r?\n?\Z")
        identities = [match[1].decode() for line in io.BytesIO(log)
                      if (match := pattern.fullmatch(line))]
        if len(identities) != 1:
            raise ValueError("missing or ambiguous verified toolchain identity")
        return identities[0]

    identity = verified_identity(qualifier_log)
    if verified_identity(receipt_log) != identity:
        raise ValueError("qualifier and publisher Rust/Cargo identities differ")
    qualifier = next(job for job in matched if job["name"] == policy.packaging_qualifier)
    # Hash the validated run/job identities and raw log as one evidence digest.
    evidence = hashlib.sha256()
    evidence.update(json.dumps({
        "run": run, "jobs": sorted(jobs, key=lambda job: job["name"]),
    }, sort_keys=True, separators=(",", ":")).encode())
    evidence.update(b"\n")
    evidence.update(hashlib.sha256(qualifier_log).digest())
    evidence.update(receipt_log)
    return Receipt(policy.repository, name, version, source, checksum, policy.workflow, policy.toolchain, identity,
                   run_id, attempt, qualifier["id"], matched[-1]["id"],
                   evidence.hexdigest()).validate()


def github_read(endpoint: str, *, pages=False, raw_log=False) -> bytes:
    """Fetch the exact public run evidence using the existing gh authentication."""
    import process_tree

    flags = (["--paginate", "--slurp"] if pages else
             ["--allow-escape-sequences"] if raw_log else [])
    result = process_tree.run(["gh", "api", *flags, endpoint], timeout=90,
                              stdout_limit=(32 if raw_log else 4) * 1024 * 1024,
                              stderr_limit=64 * 1024)
    if result.returncode:
        # Do not echo logs or authentication diagnostics.
        raise ValueError("GitHub qualification evidence unavailable")
    return result.stdout or b""


def admit_from_github(policy: Policy, name: str, version: str, source: str, checksum: str,
                      run_id: int, attempt: int, read=github_read) -> Receipt:
    """Propose, never save, an admission backed by exact official run evidence."""
    # Validate destination and identifiers before forming an API path.
    Receipt(policy.repository, name, version, source, checksum, policy.workflow, policy.toolchain, "0" * 64,
            run_id, attempt, 1, 1, "0" * 64).validate()
    root = f"repos/{policy.repository}/actions"
    run = _strict_json(read(f"{root}/runs/{run_id}/attempts/{attempt}"))
    pages = _strict_json(read(f"{root}/runs/{run_id}/attempts/{attempt}/jobs?per_page=100",
                            pages=True))
    jobs = [job for page in pages for job in page["jobs"]]
    if not pages or any(page["total_count"] != len(jobs) for page in pages):
        raise ValueError("incomplete qualification job inventory")
    matched = exact_jobs(run, jobs, policy, source, run_id, attempt)
    qualifier = next(job for job in matched if job["name"] == policy.packaging_qualifier)
    qualifier_log = read(f"{root}/jobs/{qualifier['id']}/logs", raw_log=True)
    log = read(f"{root}/jobs/{matched[-1]['id']}/logs", raw_log=True)
    return admit(policy, name, version, source, checksum, run_id, attempt, run, jobs, qualifier_log, log)


# This inventory must live at the independently pinned Atlas provider, never
# in the candidate repository. No historical workflow is approved by default.
# Entries bind exact owner/repository, historical commit and workflow path;
# skipped-job exceptions must be reviewed for that source and allowed event(s).
# A subsequent independent provider change may add reviewed contracts.
TRUSTED_HISTORICAL_POLICIES = MappingProxyType({})


def load_policy(receipt: Receipt) -> Policy:
    receipt.validate()
    key = receipt.repository, receipt.source, receipt.workflow
    policy = TRUSTED_HISTORICAL_POLICIES.get(key)
    if not isinstance(policy, Policy):
        raise ValueError("no independently trusted historical qualification policy")
    if (policy.repository, policy.workflow, policy.toolchain) != (
            receipt.repository, receipt.workflow, receipt.toolchain
    ) or policy.branch != "main" or not set(policy.events) <= {"push", "schedule", "release"}:
        raise ValueError("receipt qualification policy does not match admission")
    return policy


def reverify_admission(receipt: Receipt, read=github_read) -> Receipt:
    """Revalidate exact official attempt against the pinned historical policy.

    A candidate cannot choose its own gate list. The ledger is not proof by
    itself. Missing trusted policy or expired official evidence holds reuse.
    """
    policy = load_policy(receipt)
    admitted = admit_from_github(policy, receipt.name, receipt.version, receipt.source,
                                receipt.checksum, receipt.run_id, receipt.attempt, read)
    if admitted != receipt:
        raise ValueError("committed receipt differs from independently verified official admission")
    return receipt
