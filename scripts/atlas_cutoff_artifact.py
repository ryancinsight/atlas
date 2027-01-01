"""Unactivated authenticated artifact receipt primitives for release cutoff."""
from dataclasses import dataclass
import hashlib

from atlas_release_receipt import HEX64

MAX_ARTIFACT_BYTES = 32 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def positive(value):
    return type(value) is int and value > 0


@dataclass(frozen=True)
class Artifact:
    id: int
    job_id: int
    sha256: str
    size: int


def valid_artifact(a):
    """Reject noncanonical receipts before Python's value-equality comparison."""
    return (type(a) is Artifact and positive(a.id) and positive(a.job_id)
            and positive(a.size) and a.size <= MAX_ARTIFACT_BYTES
            and isinstance(a.sha256, str) and HEX64.fullmatch(a.sha256) is not None)


def seal_artifact(target, run, job, artifact_id, uploaded_digest, metadata):
    """Seal current metadata against independently authenticated job markers."""
    require(positive(target.repository_id) and positive(artifact_id)
            and HEX64.fullmatch(uploaded_digest)
            and all(positive(run.get(k)) for k in ("workflow_id", "id", "run_attempt"))
            and all(positive(job.get(k)) for k in ("id", "run_id", "run_attempt"))
            and job["run_id"] == run["id"] and job["run_attempt"] == run["run_attempt"]
            and run.get("head_sha") == job.get("head_sha") == target.source,
            "invalid qualified upload-step artifact identity")
    name = f"atlas-qualification-{run['workflow_id']}-{run['id']}-{run['run_attempt']}-{job['id']}"
    origin = metadata.get("workflow_run", {})
    require(positive(metadata.get("id")) and metadata["id"] == artifact_id
            and metadata.get("name") == name and metadata.get("expired") is False
            and metadata.get("digest") == "sha256:" + uploaded_digest
            and all(positive(origin.get(k)) for k in ("id", "repository_id", "head_repository_id"))
            and origin["id"] == run["id"] and origin.get("head_sha") == target.source
            and origin["repository_id"] == origin["head_repository_id"] == target.repository_id
            and origin.get("head_branch") == target.branch,
            "artifact is missing, expired, or mismatched to exact run")
    size = metadata.get("size_in_bytes")
    require(positive(size) and size <= MAX_ARTIFACT_BYTES, "invalid authenticated artifact size")
    return Artifact(artifact_id, job["id"], uploaded_digest, size)


def verify_artifact_bytes(target, run, job, artifact_id, uploaded_digest, metadata, archive):
    """Bind metadata and bytes to the authenticated exact-job upload-step log.

    The marker ID/digest must not come from the archive or candidate manifest.
    This proposal has no upload-step parser, downloader, or activation.
    """
    artifact = seal_artifact(target, run, job, artifact_id, uploaded_digest, metadata)
    require(isinstance(archive, bytes) and len(archive) == artifact.size
            and hashlib.sha256(archive).hexdigest() == artifact.sha256,
            "artifact bytes differ from authenticated upload")
    return artifact
