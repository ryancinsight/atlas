"""Unactivated exact-source qualification and publication-cutoff proposal.

Only a future independently pinned provider may authorize a policy and attach
an authenticated artifact verifier. This module cannot request tokens, publish,
or create a production receipt. Test callers inject synthetic API responses.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Callable
from urllib.parse import urlencode, quote

from atlas_release_admission import github_read
from atlas_release_archive import _strict_json
from atlas_release_receipt import HEX40, HEX64, NAME, VERSION, REPOSITORY, WORKFLOW
from atlas_cutoff_artifact import (Artifact, require, positive, valid_artifact,
                                   verify_artifact_bytes, seal_artifact)



@dataclass(frozen=True)
class Workflow:
    id: int
    path: str
    # Exact API path@SHA and separately reported SHA (including nested
    # reusable workflow references) from the independently reviewed revision.
    references: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Job:
    name: str
    steps: tuple[tuple[int, str, str], ...]


@dataclass(frozen=True)
class Qualification:
    workflow: Workflow
    events: tuple[str, ...]
    jobs: tuple[Job, ...]


@dataclass(frozen=True)
class Target:
    repository: str
    repository_id: int
    branch: str
    source: str
    package: str
    version: str
    # This first proposal permits only a current-default-head release,
    # not maintenance branches. Explicit release tags must also peel to head.
    tag: str | None = None


@dataclass(frozen=True)
class Policy:
    target: Target
    publisher: Workflow
    qualifications: tuple[Qualification, ...]


@dataclass(frozen=True)
class Invocation:
    id: int
    attempt: int
    event: str


@dataclass(frozen=True)
class Witness:
    workflow_id: int
    run_id: int
    run_number: int
    attempt: int
    job_ids: tuple[int, ...]
    evidence_sha256: str
    artifacts: tuple[Artifact, ...]


@dataclass(frozen=True)
class Cutoff:
    policy: Policy
    invocation: Invocation
    witnesses: tuple[Witness, ...]


# Never let a candidate-controlled policy select its own evidence. A successor
# must independently review exact workflow blobs, identities and package scope.
TRUSTED_CUTOFF_POLICIES = MappingProxyType({})


def validate_workflow(workflow, owner):
    require(positive(workflow.id) and WORKFLOW.fullmatch(workflow.path),
            "invalid reviewed workflow identity")
    require(type(workflow.references) is tuple
            and all(type(entry) is tuple and len(entry) == 2 for entry in workflow.references)
            and len(set(workflow.references)) == len(workflow.references),
            "duplicate reviewed workflow references")
    for path, sha in workflow.references:
        source, separator, pinned = path.partition("@")
        parts = source.split("/", 2)
        require(separator == "@" and pinned == sha and HEX40.fullmatch(sha)
                and len(parts) == 3 and parts[0] == owner
                and REPOSITORY.fullmatch("/".join(parts[:2]))
                and all(x not in (".", "..") for x in parts[:2])
                and WORKFLOW.fullmatch(parts[2]),
                "reviewed reusable workflow is not canonical and immutable")


def validate_target(t):
    require(type(t) is Target, "invalid reviewed release target type")
    require(REPOSITORY.fullmatch(t.repository) and all(p not in (".", "..") for p in t.repository.split("/"))
            and positive(t.repository_id) and t.branch in ("main", "master")
            and HEX40.fullmatch(t.source) and NAME.fullmatch(t.package)
            and VERSION.fullmatch(t.version), "invalid reviewed release target")
    require(t.tag is None or t.tag == f"crate-{t.package}-v{t.version}",
            "reviewed release tag does not match selected package")


def validate_policy(policy):
    t = policy.target
    validate_target(t)
    owner = t.repository.split("/")[0]
    validate_workflow(policy.publisher, owner)
    require(type(policy.qualifications) is tuple and bool(policy.qualifications), "no reviewed native qualification")
    ids = [q.workflow.id for q in policy.qualifications]
    require(len(ids) == len(set(ids)) and policy.publisher.id not in ids,
            "duplicate or self-attesting qualification workflow")
    for q in policy.qualifications:
        validate_workflow(q.workflow, owner)
        require(type(q.events) is tuple and bool(q.events) and len(set(q.events)) == len(q.events)
                and set(q.events) <= {"push", "workflow_dispatch"},
                "invalid landed qualification event scope")
        require(type(q.jobs) is tuple and bool(q.jobs) and len({j.name for j in q.jobs}) == len(q.jobs),
                "duplicate or empty qualification job policy")
        for job in q.jobs:
            steps = job.steps
            require(type(steps) is tuple and bool(job.name) and bool(steps)
                    and all(type(step) is tuple and len(step) == 3 for step in steps)
                    and any(c == "success" for _, _, c in steps)
                    and all(positive(n) and bool(name) and c in ("success", "skipped")
                            for n, name, c in steps)
                    and all(a[0] < b[0] for a, b in zip(steps, steps[1:]))
                    and len({name for _, name, _ in steps}) == len(steps),
                    "invalid qualification step inventory")


def reviewed_policy(target):
    # Validate before key lookup: Python aliases equal float and integer keys.
    validate_target(target)
    policy = TRUSTED_CUTOFF_POLICIES.get(target)
    require(isinstance(policy, Policy) and policy.target == target,
            "no independently reviewed publication cutoff policy")
    validate_policy(policy)
    return policy


def read_json(read, endpoint, **options):
    return _strict_json(read(endpoint, **options))


def complete_pages(read, endpoint, field):
    pages = read_json(read, endpoint, pages=True)
    require(isinstance(pages, list) and bool(pages), "missing authenticated result pages")
    totals = [p.get("total_count") for p in pages]
    require(all(type(n) is int and n >= 0 and n == totals[0] for n in totals),
            "inconsistent authenticated result count")
    rows = [row for page in pages for row in page[field]]
    require(len(rows) == totals[0], "truncated authenticated result")
    return rows


def validate_run(run, target, workflow, branch, events):
    require(isinstance(run.get("referenced_workflows"), list), "missing workflow invocation references")
    refs = [(entry["path"], entry["sha"]) for entry in run["referenced_workflows"]]
    require(positive(run.get("repository", {}).get("id"))
            and positive(run.get("head_repository", {}).get("id"))
            and run["repository"]["id"] == target.repository_id
            and run["head_repository"]["id"] == target.repository_id
            and run["repository"].get("full_name") == target.repository
            and run["head_repository"].get("full_name") == target.repository
            and run.get("head_sha") == target.source and run.get("head_branch") == branch
            and positive(run.get("workflow_id")) and run["workflow_id"] == workflow.id and run.get("path") == workflow.path
            and run.get("event") in events and all(positive(run.get(k)) for k in
                                                  ("id", "run_number", "run_attempt"))
            and len(set(refs)) == len(refs) and set(refs) == set(workflow.references),
            "foreign, changed, or unreviewed workflow invocation")


def workflow_identity(read, target, workflow):
    root = f"repos/{target.repository}/actions/workflows/{workflow.id}"
    meta = read_json(read, root)
    require(positive(meta.get("id")) and meta["id"] == workflow.id and meta.get("path") == workflow.path
            and meta.get("state") == "active", "workflow identity or state changed")
    return root


def current_ref(read, target):
    root = f"repos/{target.repository}"
    repo = read_json(read, root)
    require(positive(repo.get("id")) and repo["id"] == target.repository_id
            and repo.get("full_name") == target.repository
            and repo.get("default_branch") == target.branch, "release repository/default branch changed")
    ref = read_json(read, f"{root}/git/ref/heads/{target.branch}")
    require(ref.get("ref") == f"refs/heads/{target.branch}"
            and ref.get("object", {}).get("type") == "commit"
            and ref["object"].get("sha") == target.source,
            "release source is no longer exact default head")
    if target.tag is None:
        return
    ref = read_json(read, f"{root}/git/ref/tags/{quote(target.tag, safe='')}")
    require(ref.get("ref") == f"refs/tags/{target.tag}", "wrong release tag")
    obj = ref["object"]
    if obj.get("type") == "tag":
        require(HEX40.fullmatch(obj["sha"]), "invalid annotated release tag")
        annotated = read_json(read, f"{root}/git/tags/{obj['sha']}")
        require(annotated.get("sha") == obj["sha"] and annotated.get("tag") == target.tag,
                "wrong annotated release tag")
        obj = annotated["object"]
    require(obj.get("type") == "commit" and obj.get("sha") == target.source,
            "release tag no longer peels to exact source")


def active_publisher(read, policy, invocation):
    t = policy.target
    expected_events = ("release",) if t.tag else ("push", "schedule")
    require(positive(invocation.id) and positive(invocation.attempt)
            and invocation.event in expected_events, "unreviewed publication event")
    workflow_identity(read, t, policy.publisher)
    root = f"repos/{t.repository}/actions/runs/{invocation.id}"
    # Read the current run, not just the requested older attempt.
    run = read_json(read, root)
    validate_run(run, t, policy.publisher, t.tag or t.branch, expected_events)
    require(run["id"] == invocation.id and run["run_attempt"] == invocation.attempt
            and run["event"] == invocation.event and run["status"] == "in_progress",
            "publication invocation is no longer current and active")


def latest_qualification(read, target, q):
    workflow = q.workflow
    root = workflow_identity(read, target, workflow)
    runs = []
    for event in q.events:
        query = urlencode({"branch": target.branch, "head_sha": target.source,
                           "event": event, "per_page": 100})
        selected = complete_pages(read, root + "/runs?" + query, "workflow_runs")
        for run in selected:
            validate_run(run, target, workflow, target.branch, (event,))
        runs.extend(selected)
    require(bool(runs) and len({r["id"] for r in runs}) == len(runs)
            and len({r["run_number"] for r in runs}) == len(runs),
            "missing or ambiguous applicable qualification run")
    current = max(runs, key=lambda r: r["run_number"])
    require(current.get("status") == "completed" and current.get("conclusion") == "success",
            "latest qualification is not successful")
    api = f"repos/{target.repository}/actions/runs/{current['id']}"
    # Re-read current run (a new attempt may have begun after listing).
    latest = read_json(read, api)
    validate_run(latest, target, workflow, target.branch, (current["event"],))
    keys = ("id", "run_number", "run_attempt", "status", "conclusion")
    require(all(latest[k] == current[k] for k in keys), "qualification attempt changed")
    attempt_api = f"{api}/attempts/{current['run_attempt']}"
    attempt = read_json(read, attempt_api)
    validate_run(attempt, target, workflow, target.branch, (current["event"],))
    require(all(attempt[k] == current[k] for k in keys), "wrong qualification attempt")
    jobs = complete_pages(read, attempt_api + "/jobs?per_page=100", "jobs")
    validate_jobs(jobs, q, attempt)
    return attempt, jobs


def validate_jobs(jobs, qualification, run):
    expected = {j.name: j for j in qualification.jobs}
    require(len(jobs) == len(expected) and {j.get("name") for j in jobs} == set(expected)
            and len({j.get("id") for j in jobs}) == len(jobs), "inexact qualification jobs")
    for job in jobs:
        require(all(positive(job.get(k)) for k in ("id", "run_id", "run_attempt"))
                and job["run_id"] == run["id"]
                and job["run_attempt"] == run["run_attempt"] and job.get("head_sha") == run["head_sha"]
                and job.get("status") == "completed" and job.get("conclusion") == "success",
                "required qualification job did not succeed")
        policy = expected[job["name"]]
        steps = job["steps"]
        require(all(positive(s.get("number")) and s.get("status") == "completed"
                    for s in steps)
                and tuple((s["number"], s["name"], s.get("conclusion")) for s in steps)
                    == policy.steps,
                "inexact qualification step inventory or conclusion")


@dataclass(frozen=True)
class Evidence:
    sha256: str
    artifacts: tuple[Artifact, ...]



def snapshot(policy: Policy, invocation: Invocation, verify_evidence: Callable, read=github_read):
    """Pure candidate. The evidence callback must be independently trusted.

    No production entry point exists until a pinned workflow/evidence adapter
    is reviewed. A bare success or candidate-provided digest is not evidence.
    """
    validate_policy(policy)
    current_ref(read, policy.target)
    active_publisher(read, policy, invocation)
    witnesses = []
    seen_jobs = set()
    seen_artifacts = set()
    for q in policy.qualifications:
        run, jobs = latest_qualification(read, policy.target, q)
        evidence = verify_evidence(policy.target, q, run, jobs)
        require(isinstance(evidence, Evidence) and isinstance(evidence.sha256, str) and HEX64.fullmatch(evidence.sha256),
                "authenticated native evidence unavailable")
        job_ids = tuple(sorted(j["id"] for j in jobs))
        require(not seen_jobs.intersection(job_ids), "duplicate cross-lane qualification jobs")
        seen_jobs.update(job_ids)
        artifacts = evidence.artifacts
        require(isinstance(artifacts, tuple) and all(valid_artifact(a) for a in artifacts)
                and tuple(sorted(a.job_id for a in artifacts)) == job_ids
                and len({a.id for a in artifacts}) == len(artifacts)
                and not seen_artifacts.intersection(a.id for a in artifacts),
                "inexact or duplicate authenticated artifact inventory")
        seen_artifacts.update(a.id for a in artifacts)
        witnesses.append(Witness(q.workflow.id, run["id"], run["run_number"], run["run_attempt"],
                                 job_ids, evidence.sha256, artifacts))
    # Re-read all lanes after the evidence callbacks. They may take time,
    # and an earlier lane's newest attempt may have changed meanwhile.
    for q, witness in zip(policy.qualifications, witnesses):
        run, jobs = latest_qualification(read, policy.target, q)
        require((run["id"], run["run_number"], run["run_attempt"], tuple(sorted(j["id"] for j in jobs))) ==
                (witness.run_id, witness.run_number, witness.attempt, witness.job_ids),
                "qualification changed while verifying evidence")
        for artifact in witness.artifacts:
            job = next(j for j in jobs if j["id"] == artifact.job_id)
            metadata = read_json(read, f"repos/{policy.target.repository}/actions/artifacts/{artifact.id}")
            require(seal_artifact(policy.target, run, job, artifact.id, artifact.sha256, metadata)
                    == artifact, "authenticated artifact changed after evidence verification")
    active_publisher(read, policy, invocation)
    current_ref(read, policy.target)
    return Cutoff(policy, invocation, tuple(witnesses))


def recheck(initial: Cutoff, policy: Policy, verify_evidence: Callable, read=github_read):
    """Call immediately before token issuance and again immediately before upload.

    Detect a changed latest run, attempt, job, evidence digest, source or tag.
    This is a bounded last-read cutoff, not a transaction locking GitHub.
    """
    require(initial.policy == policy, "publication cutoff policy changed")
    latest = snapshot(policy, initial.invocation, verify_evidence, read)
    require(latest == initial, "qualification changed after initial verification")
    return latest
