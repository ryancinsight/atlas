"""Verify reuse of a previously qualified Cargo artifact from a reviewed ledger.

Receipt admission is a separate, reviewed operation. Registry presence, a tag,
or an arbitrary green workflow cannot create an admission.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from atlas_release_archive import MAX_ARCHIVE, archive_payload, _strict_json
from atlas_release_provider import identity

from atlas_stack import load_sibling

drift = load_sibling("atlas_published_drift_receipt",
                     Path(__file__).with_name("atlas-published-drift.py"))

MAX_LEDGER = 4 * 1024 * 1024
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
NAME = re.compile(r"[a-z0-9][a-z0-9_-]*\Z")
CORE = r"(?:0|[1-9][0-9]*)"
PRE = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][A-Za-z0-9-]*)"
BUILD = r"[A-Za-z0-9-]+"
VERSION = re.compile(
    rf"{CORE}\.{CORE}\.{CORE}(?:-{PRE}(?:\.{PRE})*)?(?:\+{BUILD}(?:\.{BUILD})*)?\Z"
)
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
WORKFLOW = re.compile(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml\Z")

def read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"receipt input too large: {path.name}")
    return data

def fetch_bounded(url: str) -> tuple[int, bytes]:
    if url.startswith(drift.API_PREFIX):
        drift.API_THROTTLE.wait()
    budget = MAX_ARCHIVE if url.startswith("https://static.crates.io/") else MAX_LEDGER
    return identity.read_url(url, budget)

@dataclass(frozen=True)
class Receipt:
    repository: str
    name: str
    version: str
    source: str
    checksum: str
    workflow: str
    toolchain: str
    toolchain_identity: str
    run_id: int
    attempt: int
    qualification_job: int
    receipt_job: int
    evidence_sha256: str

    def validate(self):
        strings = ((self.repository, REPOSITORY), (self.name, NAME),
                   (self.version, VERSION), (self.source, HEX40),
                   (self.checksum, HEX64), (self.workflow, WORKFLOW),
                   (self.evidence_sha256, HEX64), (self.toolchain_identity, HEX64), (self.toolchain, re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")))
        ids = (self.run_id, self.attempt, self.qualification_job, self.receipt_job)
        if (any(not isinstance(value, str) or pattern.fullmatch(value) is None
                for value, pattern in strings)
                or any(part in (".", "..") for part in self.repository.split("/"))
                or any(type(value) is not int or value <= 0 for value in ids)):
            raise ValueError("invalid publication receipt identity")
        return self

def select_receipt(data: bytes, repository: str, name: str, version: str) -> Receipt:
    if len(data) > MAX_LEDGER:
        raise ValueError("receipt ledger exceeds budget")
    ledger = _strict_json(data)
    if (not isinstance(ledger, dict) or set(ledger) != {"schema", "receipts"}
            or type(ledger["schema"]) is not int or ledger["schema"] != 1
            or not isinstance(ledger["receipts"], list)):
        raise ValueError("invalid receipt ledger schema")
    result = {}
    for fields in ledger["receipts"]:
        if not isinstance(fields, dict):
            raise ValueError("invalid receipt ledger record")
        receipt = Receipt(**fields).validate()
        key = receipt.repository, receipt.name, receipt.version
        if key in result:
            raise ValueError(f"duplicate publication receipt: {key}")
        result[key] = receipt
    try:
        return result[repository, name, version]
    except KeyError as error:
        raise ValueError("no reviewed receipt for this exact package") from error

def verify_reuse(receipt: Receipt, current: str, candidate: bytes, package_path: str,
                 ancestor, source_matches, fetch=fetch_bounded):
    """Validate admitted identity against a freshly packaged, exact clean checkout.

    This pure helper requires a freshly Cargo-produced candidate and a caller
    proving historical/current Git source payload identities. It is not a CLI
    for user-supplied archives.
    Comparing all bytes (including locks) is intentionally conservative.
    """
    receipt.validate()
    if not isinstance(current, str) or HEX40.fullmatch(current) is None:
        raise ValueError("expected exact current source SHA")
    if not ancestor(receipt.source, current):
        raise ValueError("publication source is not an ancestor of the candidate")
    entries = drift.index_versions(receipt.name, fetch)
    row = None if entries is None else entries.get(receipt.version)
    if row is None or row.yanked or row.checksum != receipt.checksum:
        raise ValueError("missing, yanked or mismatched registry receipt")
    if receipt.repository.split("/")[0] not in drift.crate_owners(receipt.name, fetch):
        raise ValueError("unexpected crate owner")
    status, old = fetch(drift.CRATE_URL.format(name=receipt.name, version=receipt.version))
    if status != 200 or hashlib.sha256(old).hexdigest() != receipt.checksum:
        raise ValueError("published archive checksum mismatch")
    published = archive_payload(old, receipt.name, receipt.version, receipt.source, package_path)
    local = archive_payload(candidate, receipt.name, receipt.version, current, package_path)
    source_matches(receipt.source, package_path, published)
    source_matches(current, package_path, local)
    if published != local:
        raise ValueError("package payload drift: bump and qualify the crate")
    return receipt
