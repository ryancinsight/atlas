"""Uncalled PR candidate identity foundation for Atlas #1017.

The source and metadata validators do not authorize a verifier or authenticate
their inputs. Only a future independently protected transport may do so.
No workflow, publication route, or member qualification is activated here.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import os
from pathlib import Path
import re
import subprocess
from collections.abc import Mapping

from atlas_git_process import GitProcessError, execute
from atlas_release_provider import identity, strict

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
WORKFLOW = re.compile(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml")
MAX_EVENT_BYTES = 16 * 1024 * 1024
MAX_METADATA_BYTES = 4 * 1024 * 1024
MAX_GIT_OBJECT = 1024 * 1024


class CandidateError(RuntimeError):
    """Exact candidate source or metadata could not be established."""


def require(condition, detail):
    if not condition:
        raise CandidateError(detail)


def positive(value):
    return type(value) is int and value > 0


def commit_sha(value):
    require(type(value) is str and SHA.fullmatch(value), "expected full lowercase Git SHA")
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def reject_nonfinite(value):
    # Reuse the canonical parser. JSON exponent overflow is not a literal
    # NaN/Infinity constant; inspect parsed floats without copying the tree.
    stack = [iter((value,))]
    while stack:
        try:
            item = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        if type(item) is float:
            require(math.isfinite(item), "nonfinite candidate JSON number")
        elif type(item) is dict:
            stack.append(iter(item.values()))
        elif type(item) is list:
            stack.append(iter(item))


def parse_object(raw, limit):
    require(type(raw) is bytes and 0 < len(raw) <= limit, "missing or oversized candidate JSON")
    try:
        value = identity.parse_json(raw)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise CandidateError("malformed or ambiguous candidate JSON") from exc
    require(type(value) is dict, "candidate JSON is not an object")
    reject_nonfinite(value)
    return value


def git(repo, *args):
    # execute sanitizes repository-selection variables, including the
    # no-replacement environment flag. Explicit options are therefore needed.
    try:
        result = execute(repo, ("--no-replace-objects", "--no-optional-locks", "-c",
                               "core.fsmonitor=false", *args),
                         env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, timeout=30)
    except GitProcessError as exc:
        raise CandidateError("exact candidate Git operation failed") from exc
    require(result.returncode == 0, "exact candidate Git object unavailable")
    return result.stdout


def reject_alternate_history(repo):
    require(not any(key in os.environ for key in ("GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
                                                   "GIT_REPLACE_REF_BASE")),
            "candidate Git history environment override")
    require(not os.path.lexists(repo / ".git/info/grafts")
            and not git(repo, "for-each-ref", "--count=1", "refs/replace"),
            "candidate Git replacement or graft history")


def object_bytes(repo, kind, oid):
    commit_sha(oid)
    require(kind in ("commit", "blob"), "unsupported candidate Git object kind")
    require(git(repo, "cat-file", "-t", oid).strip() == kind.encode(),
            "candidate Git object has wrong kind")
    size = git(repo, "cat-file", "-s", oid).strip()
    require(re.fullmatch(rb"[0-9]{1,8}", size) and int(size) <= MAX_GIT_OBJECT,
            "candidate Git object exceeds proof budget")
    raw = git(repo, "cat-file", kind, oid)
    require(len(raw) == int(size), "candidate Git object length changed")
    # Git's storage filename is not an independent proof of its contents.
    # This is Git SHA-1 object identity, not a new cryptographic protocol.
    object_id = hashlib.sha1(usedforsecurity=False)
    object_id.update(f"{kind} {len(raw)}\0".encode("ascii"))
    object_id.update(raw)
    require(object_id.hexdigest() == oid, "candidate Git object content does not match OID")
    return raw


def ordered_parents(repo, merge, base, head):
    """Inspect immutable commit headers, not shallow revision walks/messages."""
    base, head, merge = map(commit_sha, (base, head, merge))
    reject_alternate_history(repo)
    require(git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip() == merge,
            "checked-out HEAD is not event merge commit")
    raw = object_bytes(repo, "commit", merge)
    header, separator, _ = raw.partition(b"\n\n")
    require(separator, "candidate merge commit lacks complete headers")
    parents = [line[7:].decode("ascii") for line in header.splitlines()
               if line.startswith(b"parent ")]
    require(parents == [base, head] and base != head, "merge lacks exact ordered PR parents")
    for parent in (base, head):
        require(git(repo, "cat-file", "-t", parent).strip() == b"commit",
                "exact PR parent object unavailable")
    reject_alternate_history(repo)
    return tuple(parents)


def candidate_parents(event, base, head):
    try:
        pr = event["pull_request"]
        require(pr["base"]["sha"] == base and pr["head"]["sha"] == head,
                "runner event PR parent mismatch")
        require(event["repository"]["full_name"] == pr["base"]["repo"]["full_name"],
                "runner event base repository mismatch")
    except (KeyError, TypeError) as exc:
        raise CandidateError("malformed pull_request event") from exc


def acquire_candidate(repo, base, head):
    """Historical #1017 ordered-parent seam, not current-base authorization."""
    require(os.environ.get("GITHUB_EVENT_NAME") == "pull_request", "expected pull_request job")
    base, head = map(commit_sha, (base, head))
    merge = commit_sha(os.environ.get("GITHUB_SHA"))
    path = os.environ.get("GITHUB_EVENT_PATH")
    require(path, "pull_request event file missing")
    with Path(path).open("rb") as source:
        event = parse_object(source.read(MAX_EVENT_BYTES + 1), MAX_EVENT_BYTES)
    candidate_parents(event, base, head)
    ordered_parents(Path(repo), merge, base, head)
    return merge


@dataclass(frozen=True)
class Binding:
    repository: str
    repository_id: int
    pr: int
    pr_id: int
    base_ref: str
    head_ref: str
    base: str
    head: str
    merge: str
    head_tree: str
    merge_tree: str
    workflow_id: int
    workflow_path: str
    workflow_commit: str
    workflow_sha256: str
    run_id: int
    attempt: int
    event_sha256: str
    require_head_equivalence: bool = False


@dataclass(frozen=True)
class Metadata:
    """Raw synthetic API inputs; no authentication is supplied by this type."""
    repository: bytes
    current_base: bytes
    pull_request: bytes
    merge_ref: bytes
    workflow: bytes
    run: bytes
    attempt: bytes


@dataclass(frozen=True)
class Observation:
    """Matched source and supplied metadata; explicitly not a trust receipt."""
    binding: Binding
    parents: tuple[str, str]


def validate_binding(b):
    require(type(b) is Binding and type(b.repository) is str and REPOSITORY.fullmatch(b.repository)
            and all(p not in (".", "..") for p in b.repository.split("/"))
            and all(positive(v) for v in (b.repository_id, b.pr, b.pr_id, b.workflow_id,
                                         b.run_id, b.attempt))
            and b.base_ref in ("main", "master") and type(b.head_ref) is str
            and bool(b.head_ref) and b.head_ref != b.base_ref
            and not any(ord(ch) < 32 for ch in b.head_ref)
            and type(b.workflow_path) is str and WORKFLOW.fullmatch(b.workflow_path)
            and type(b.require_head_equivalence) is bool, "invalid reviewed candidate binding")
    for value in (b.base, b.head, b.merge, b.head_tree, b.merge_tree, b.workflow_commit):
        commit_sha(value)
    require(b.base != b.head and b.merge not in (b.base, b.head)
            and all(type(v) is str and DIGEST.fullmatch(v)
                    for v in (b.workflow_sha256, b.event_sha256)),
            "invalid candidate object or digest identity")


def expected_environment(b):
    return {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REPOSITORY": b.repository,
            "GITHUB_REPOSITORY_ID": str(b.repository_id), "GITHUB_SHA": b.merge,
            "GITHUB_RUN_ID": str(b.run_id), "GITHUB_RUN_ATTEMPT": str(b.attempt),
            "GITHUB_WORKFLOW_SHA": b.workflow_commit,
            "GITHUB_WORKFLOW_REF": f"{b.repository}/{b.workflow_path}@refs/pull/{b.pr}/merge"}


def repo_identity(value, b):
    return (type(value) is dict and positive(value.get("id"))
            and value["id"] == b.repository_id and value.get("full_name") == b.repository)


def pr_identity(pr, b):
    require(type(pr) is dict and positive(pr.get("id")) and positive(pr.get("number"))
            and pr["id"] == b.pr_id and pr["number"] == b.pr, "wrong PR association")
    for key, sha, ref in (("base", b.base, b.base_ref), ("head", b.head, b.head_ref)):
        side = pr.get(key)
        require(type(side) is dict and side.get("sha") == sha and side.get("ref") == ref,
                "wrong PR association")
        repo = side.get("repo")
        require(type(repo) is dict and positive(repo.get("id")) and repo["id"] == b.repository_id,
                "wrong PR repository association")


def verify_event(b, event_bytes, env: Mapping):
    require(digest(event_bytes) == b.event_sha256, "candidate event digest differs")
    require(isinstance(env, Mapping)
            and all(env.get(key) == value for key, value in expected_environment(b).items()),
            "trusted runtime identity differs")
    event = parse_object(event_bytes, MAX_EVENT_BYTES)
    candidate_parents(event, b.base, b.head)
    require(repo_identity(event["repository"], b) and type(event["number"]) is int
            and event["number"] == b.pr, "wrong event repository or PR")
    pr = event["pull_request"]
    pr_identity(pr, b)
    require(repo_identity(pr["base"]["repo"], b) and repo_identity(pr["head"]["repo"], b)
            and pr["state"] == "open" and pr["merged"] is False
            and pr["merge_commit_sha"] == b.merge, "event no longer identifies reviewed candidate")


def ref_identity(ref, name, sha):
    require(type(ref) is dict and ref.get("ref") == name, "current Git reference differs")
    obj = ref.get("object")
    require(type(obj) is dict and obj.get("type") == "commit" and obj.get("sha") == sha,
            "current Git reference differs")


def verify_run(run, b):
    require(all(positive(run.get(k)) for k in ("id", "run_attempt", "workflow_id"))
            and run["id"] == b.run_id and run["run_attempt"] == b.attempt
            and run["workflow_id"] == b.workflow_id and run["path"] == b.workflow_path
            and run["event"] == "pull_request" and run["head_sha"] == b.head
            and run["head_branch"] == b.head_ref and run["status"] == "in_progress"
            and run["conclusion"] is None and repo_identity(run["repository"], b)
            and repo_identity(run["head_repository"], b)
            and type(run["referenced_workflows"]) is list and not run["referenced_workflows"]
            and type(run["pull_requests"]) is list and len(run["pull_requests"]) == 1,
            "run or attempt does not identify exact active PR workflow")
    pr_identity(run["pull_requests"][0], b)


def verify_metadata(b, supplied):
    require(type(supplied) is Metadata, "missing independently acquired metadata")
    repo, current, pr, merge_ref, workflow, run, attempt = (
        parse_object(raw, MAX_METADATA_BYTES) for raw in (
            supplied.repository, supplied.current_base, supplied.pull_request,
            supplied.merge_ref, supplied.workflow, supplied.run, supplied.attempt))
    require(repo_identity(repo, b) and repo["default_branch"] == b.base_ref,
            "repository/default branch identity differs")
    # PR payload and Actions run can agree on an old base; the authoritative
    # current branch ref is separate and mandatory.
    ref_identity(current, f"refs/heads/{b.base_ref}", b.base)
    pr_identity(pr, b)
    require(pr["state"] == "open" and pr["merged"] is False and pr["mergeable"] is True
            and pr["mergeable_state"] in ("blocked", "clean", "unstable")
            and pr["merge_commit_sha"] == b.merge
            and repo_identity(pr["head"]["repo"], b) and repo_identity(pr["base"]["repo"], b),
            "current open PR or merge candidate changed")
    ref_identity(merge_ref, f"refs/pull/{b.pr}/merge", b.merge)
    require(positive(workflow.get("id")) and workflow["id"] == b.workflow_id
            and workflow["path"] == b.workflow_path and workflow["state"] == "active",
            "official workflow identity differs")
    verify_run(run, b)
    verify_run(attempt, b)


def workflow_blob(repo, b):
    require(git(repo, "rev-parse", "--verify", b.workflow_commit + "^{commit}").decode().strip()
            == b.workflow_commit, "workflow commit unavailable")
    record = git(repo, "ls-tree", "-rz", b.workflow_commit, "--", b.workflow_path)
    match = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t"
                         + re.escape(b.workflow_path.encode()) + rb"\x00", record)
    require(match is not None, "workflow is not an exact regular Git blob")
    require(digest(object_bytes(repo, "blob", match[1].decode("ascii"))) == b.workflow_sha256,
            "workflow committed bytes differ")


def verify_git(b, head_root, merge_root):
    head_root, merge_root = Path(head_root), Path(merge_root)
    require(head_root != merge_root and not head_root.is_relative_to(merge_root)
            and not merge_root.is_relative_to(head_root), "candidate checkout roots alias")
    strict.strict_checkout(head_root, b.head, required=("Cargo.toml", b.workflow_path))
    strict.strict_checkout(merge_root, b.merge, required=("Cargo.toml", b.workflow_path))
    reject_alternate_history(head_root)
    parents = ordered_parents(merge_root, b.merge, b.base, b.head)
    require(git(head_root, "rev-parse", "HEAD^{tree}").decode().strip() == b.head_tree
            and git(merge_root, "rev-parse", "HEAD^{tree}").decode().strip() == b.merge_tree,
            "candidate head or merge tree differs")
    if b.require_head_equivalence:
        require(b.head_tree == b.merge_tree, "candidate head tree is not merge-equivalent")
        git(head_root, "merge-base", "--is-ancestor", b.base, b.head)
    workflow_blob(merge_root, b)
    strict.strict_checkout(head_root, b.head, required=("Cargo.toml", b.workflow_path))
    strict.strict_checkout(merge_root, b.merge, required=("Cargo.toml", b.workflow_path))
    reject_alternate_history(head_root)
    reject_alternate_history(merge_root)
    return parents


def compare_fixture(b, head_root, merge_root, event_bytes, env, supplied):
    """Compare one supplied snapshot, not a live or authenticated proof.

    A future independent caller must reacquire official metadata and event
    identity at admission and completion, compare observations, and require
    current-base qualification again at the actual merge.
    """
    try:
        validate_binding(b)
        verify_event(b, event_bytes, env)
        verify_metadata(b, supplied)
        parents = verify_git(b, head_root, merge_root)
    except (KeyError, TypeError, UnicodeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        raise CandidateError("candidate source or supplied metadata malformed") from exc
    return Observation(b, parents)
