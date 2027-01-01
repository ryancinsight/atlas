"""Non-production hosted artifact qualification; no publisher authority.

A running synthetic fixture checks the completed producer job only; a later
manual replay checks an exact completed fixture run. Neither admits evidence.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from atlas_cutoff_artifact import MAX_ARTIFACT_BYTES, positive, require, seal_artifact
from atlas_cutoff_evidence import JobEvidence, verify_job_evidence
from atlas_release_admission import github_read
from atlas_release_cutoff import (Job, Qualification, Target, Workflow, complete_pages,
                                  read_json, validate_jobs, validate_run, workflow_identity)
from atlas_release_receipt import HEX40
import process_tree

REPOSITORY = "ryancinsight/atlas"
WORKFLOW = ".github/workflows/release-evidence-fixture.yml"
PRODUCER = "Synthetic receipt producer"
VERIFIER = "Read-only receipt verifier"
STEPS = ("Set up job", "Check out fixture source", "Identify producer and create synthetic receipt",
         "Upload synthetic evidence", "Record Atlas qualification upload",
         "Post Check out fixture source", "Complete job")
VERIFIER_STEPS = ("Set up job", "Check out fixture source", "Verify exact synthetic GitHub artifact",
                  "Post Check out fixture source", "Complete job")
GROUP = """Run printf 'Atlas qualification artifact ID %s SHA-256 %s\\n' "$ARTIFACT_ID" "$ARTIFACT_DIGEST" """.rstrip()
PAYLOAD = b"Atlas synthetic artifact fixture; no native execution or release evidence.\n"


def decimal(value):
    require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value), "invalid fixture numeric ID")
    return int(value)


@dataclass(frozen=True)
class Fixture:
    repo_id: int
    source: str
    branch: str
    run_id: int
    attempt: int
    event: str

    @classmethod
    def env(cls):
        require(os.environ["GITHUB_REPOSITORY"] == REPOSITORY, "foreign fixture repository")
        return cls(decimal(os.environ["GITHUB_REPOSITORY_ID"]), os.environ["FIXTURE_SOURCE"],
                   os.environ["FIXTURE_BRANCH"], decimal(os.environ["GITHUB_RUN_ID"]),
                   decimal(os.environ["GITHUB_RUN_ATTEMPT"]), os.environ["GITHUB_EVENT_NAME"])


def inspect_fixture(f, read, completed=False):
    require(positive(f.repo_id) and positive(f.run_id) and positive(f.attempt)
            and HEX40.fullmatch(f.source)
            and bool(f.branch) and f.event in ("pull_request", "workflow_dispatch"),
            "invalid synthetic fixture context")
    root = f"repos/{REPOSITORY}/actions"
    path = f"{root}/runs/{f.run_id}"
    run = read_json(read, path)
    require(positive(run.get("workflow_id")), "invalid fixture workflow identity")
    target = Target(REPOSITORY, f.repo_id, f.branch, f.source, "synthetic-fixture", "0.0.0")
    workflow = Workflow(run["workflow_id"], WORKFLOW)
    validate_run(run, target, workflow, f.branch, (f.event,))
    workflow_identity(read, target, workflow)
    expected_status = "completed" if completed else "in_progress"
    require(run["id"] == f.run_id and run["run_attempt"] == f.attempt
            and run["status"] == expected_status
            and (not completed or run["conclusion"] == "success"), "fixture is not exact expected run")
    attempt_path = f"{path}/attempts/{f.attempt}"
    attempt = read_json(read, attempt_path)
    validate_run(attempt, target, workflow, f.branch, (f.event,))
    require(all(attempt[k] == run[k] for k in ("id", "run_attempt", "status", "conclusion", "run_number")),
            "fixture attempt drifted")
    jobs = complete_pages(read, attempt_path + "/jobs?per_page=100", "jobs")
    require(len(jobs) <= 2 and len({j.get("name") for j in jobs}) == len(jobs)
            and {j.get("name") for j in jobs} <= {PRODUCER, VERIFIER}
            and all(all(positive(j.get(k)) for k in ("id", "run_id", "run_attempt"))
                    and j["run_id"] == f.run_id and j["run_attempt"] == f.attempt
                    and j.get("head_sha") == f.source for j in jobs)
            and len({j["id"] for j in jobs}) == len(jobs), "inexact fixture job inventory")
    producer = [j for j in jobs if j["name"] == PRODUCER]
    require(len(producer) == 1, "missing synthetic producer")
    return target, workflow, run, producer[0], jobs


def generate(f, directory, read=github_read):
    target, workflow, run, job, _ = inspect_fixture(f, read)
    require(job["status"] == "in_progress", "fixture producer not executing")
    receipt = dict(schema=1, repository=REPOSITORY, repository_id=f.repo_id,
                   branch=f.branch, source=f.source, workflow_id=workflow.id,
                   run_id=f.run_id, attempt=f.attempt, job_id=job["id"],
                   files={"fixture.log": hashlib.sha256(PAYLOAD).hexdigest()})
    directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    (directory / "fixture.log").write_bytes(PAYLOAD)
    (directory / "evidence.json").write_text(json.dumps(receipt), encoding="ascii")
    return f"atlas-qualification-{workflow.id}-{f.run_id}-{f.attempt}-{job['id']}"


def download_fixture(endpoint):
    # Fixed repository and numeric artifact path. gh handles its authenticated
    # official archive endpoint; never accept an artifact-supplied URL.
    require(re.fullmatch(r"repos/ryancinsight/atlas/actions/artifacts/[1-9][0-9]{0,19}/zip",
                         endpoint), "foreign fixture archive endpoint")
    result = process_tree.run(["gh", "api", "--hostname", "github.com", endpoint], timeout=60,
                              stdout_limit=MAX_ARTIFACT_BYTES, stderr_limit=64*1024)
    require(result.returncode == 0, "fixture archive unavailable")
    return result.stdout or b""


def fixture_domain(target, qualification, run, job, files):
    require(dict(files) == {"fixture.log": PAYLOAD}, "not exact synthetic fixture bytes")
    return hashlib.sha256(PAYLOAD).hexdigest()


def fixture_verifier(jobs, completed):
    require(len(jobs) == 2 and {j["name"] for j in jobs} == {PRODUCER, VERIFIER},
            "incomplete synthetic job inventory")
    verifier = next(j for j in jobs if j["name"] == VERIFIER)
    require(verifier["status"] == ("completed" if completed else "in_progress")
            and verifier["conclusion"] == ("success" if completed else None),
            "unexpected fixture verifier status")
    steps = verifier["steps"]
    require(type(steps) is list and bool(steps)
            and tuple(s["name"] for s in steps) == VERIFIER_STEPS[:len(steps)]
            and (not completed or len(steps) == len(VERIFIER_STEPS))
            and all(positive(s.get("number")) for s in steps)
            and all(a["number"] < b["number"] for a, b in zip(steps, steps[1:])),
            "inexact fixture verifier steps")
    for step in steps:
        status, result = step["status"], step["conclusion"]
        require((status == "completed" and result == "success")
                or (not completed and status in ("queued", "pending", "in_progress") and result is None),
                "unexpected fixture verifier step status")
    return verifier


def same_json(a, b):
    # REST JSON is typed; Python equality aliases bool/int/float recursively.
    return json.dumps(a, sort_keys=True, separators=(",", ":")) == json.dumps(
        b, sort_keys=True, separators=(",", ":"))


def active_progress(before, after):
    initial, final = before["steps"], after["steps"]
    order = {"queued": 0, "pending": 0, "in_progress": 1, "completed": 2}
    return len(initial) <= len(final) and all(
        (a["number"], a["name"]) == (b["number"], b["name"])
        and order[a["status"]] <= order[b["status"]]
        for a, b in zip(initial, final))


def stable_run(run):
    return tuple(run[k] for k in ("id", "run_number", "run_attempt", "workflow_id", "path", "event",
                                  "head_sha", "head_branch", "status", "conclusion"))


def stable_verifier(verifier):
    # An active verifier's current step progress may legitimately change.
    # Its identity, run, source and status/conclusion may not.
    return tuple(verifier[k] for k in ("id", "name", "run_id", "run_attempt",
                                        "head_sha", "status", "conclusion"))


def verify(f, read=github_read, download=download_fixture, completed=False):
    target, workflow, run, job, jobs = inspect_fixture(f, read, completed)
    verifier = fixture_verifier(jobs, completed)
    steps = job["steps"]
    require(tuple(s["name"] for s in steps) == STEPS
            and all(positive(s.get("number")) and s["status"] == "completed"
                    and s["conclusion"] == "success" for s in steps)
            and all(a["number"] < b["number"] for a, b in zip(steps, steps[1:])),
            "inexact successful fixture steps")
    # This inventory derives real observed step numbers only for the synthetic
    # fixture. Production contracts must be separately immutable/reviewed.
    qualification = Qualification(workflow, (f.event,),
        (Job(PRODUCER, tuple((s["number"], s["name"], "success") for s in steps)),))
    validate_jobs([job], qualification, run)
    contract = JobEvidence(PRODUCER, steps[3]["number"], steps[4]["number"], GROUP, ("fixture.log",))
    receipt, _, _ = verify_job_evidence(target, qualification, run, job, contract,
                                        fixture_domain, read, download)
    final_target, final_workflow, latest, final_job, final_jobs = inspect_fixture(f, read, completed)
    final_verifier = fixture_verifier(final_jobs, completed)
    validate_jobs([final_job], qualification, latest)
    require(final_target == target and final_workflow == workflow and stable_run(latest) == stable_run(run)
            and same_json(final_job, job) and stable_verifier(final_verifier) == stable_verifier(verifier)
            and (same_json(final_verifier, verifier) if completed else active_progress(verifier, final_verifier)),
            "synthetic fixture identity changed during evidence verification")
    metadata = read_json(read, f"repos/{REPOSITORY}/actions/artifacts/{receipt.id}")
    require(seal_artifact(target, latest, final_job, receipt.id, receipt.sha256, metadata) == receipt,
            "fixture artifact metadata changed")
    return receipt


def main():
    f = Fixture.env()
    source = process_tree.run(["git", "rev-parse", "HEAD"], timeout=10,
                              stdout_limit=128, stderr_limit=1024)
    require(source.returncode == 0 and source.stdout.strip().decode("ascii") == f.source,
            "fixture checkout source mismatch")
    if sys.argv[1:] == ["produce"]:
        name = generate(f, Path(os.environ["RUNNER_TEMP"]) / "atlas-synthetic-evidence")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as output:
            output.write(f"name={name}\n")
    elif sys.argv[1:] == ["verify"]:
        verify(f)
        # Optional manual replay of a prior completed run at same exact source
        # and branch. No arbitrary repo or release run can be selected.
        older = os.environ.get("FIXTURE_COMPLETED_RUN", "")
        if older:
            require(f.event == "workflow_dispatch", "fixture replay requires manual dispatch")
            old_id = decimal(older)
            require(old_id != f.run_id, "fixture replay requires separate completed run")
            old = read_json(github_read, f"repos/{REPOSITORY}/actions/runs/{old_id}")
            prior = Fixture(f.repo_id, f.source, f.branch, old_id, old["run_attempt"], "workflow_dispatch")
            verify(prior, completed=True)
        print("Verified synthetic hosted fixture; no production release or native receipt.")
    else:
        raise ValueError("unknown fixture command")


if __name__ == "__main__":
    main()
