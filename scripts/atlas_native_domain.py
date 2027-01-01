"""Unactivated native-domain comparison; only independently reviewed inputs.

The existing exact-job adapter authenticates the official artifact and calls
a future pinned domain parser. This module compares that parser's normalized
facts to an immutable review contract and deliberately requires independent
binary bytes. Neither a candidate-reported executable hash nor diagnostic
inventory is an independent binary witness. No production caller exists.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import re

from atlas_cutoff_artifact import positive, require
from atlas_cutoff_zip import MAX_FILES
from atlas_release_cutoff import validate_run, validate_target
from atlas_release_receipt import HEX40, HEX64

IDENT = re.compile(r"[a-zA-Z0-9_-]+(?:::[a-zA-Z0-9_-]+)*\Z")
ROLE = re.compile(r"[a-z][a-z0-9-]{0,39}\Z")
HOSTS = {"x86_64-unknown-linux-gnu", "aarch64-apple-darwin"}
# Test seam budget only. A future independently authenticated, content-addressed
# executable transport needs its own reviewed actual size/retention contract.
MAX_BINARY = 32 * 1024 * 1024


@dataclass(frozen=True)
class Binary:
    name: str
    package: str
    kind: str
    status: str
    source_blob: str
    features: tuple[str, ...]


@dataclass(frozen=True)
class Role:
    name: str
    host: str
    backend: str
    selector: tuple[str, ...]
    binaries: tuple[Binary, ...]
    # binary ID, test name, ignored flag, mismatch reason (empty = selected).
    cases: tuple[tuple[str, str, bool, str], ...]
    # Exact source-owned inner test sequence (empty for separate QR).
    inner: tuple[str, ...]
    # name, advertised, enabled, terminal. No silent capability path.
    capabilities: tuple[tuple[str, bool, bool, str], ...]


@dataclass(frozen=True)
class Inputs:
    tree: str
    workflow_blob: str
    provider: str
    lock_sha256: str
    config_sha256: str
    registration_sha256: str
    toolchain_sha256: str
    parser_sha256: str


@dataclass(frozen=True)
class NativeJob:
    repository_id: int
    source: str
    workflow_id: int
    name: str
    inputs: Inputs
    roles: tuple[Role, ...]


@dataclass(frozen=True)
class Binding:
    name: str
    before: str
    after: str
    before_identity: tuple[int, int]
    after_identity: tuple[int, int]
    size: int


@dataclass(frozen=True)
class ObservedRole:
    projection: Role
    list_sha256: str
    trace_sha256: str
    bindings: tuple[Binding, ...]


@dataclass(frozen=True)
class Observation:
    repository_id: int
    source: str
    workflow_id: int
    run_id: int
    attempt: int
    job_id: int
    inputs: Inputs
    roles: tuple[ObservedRole, ...]


@dataclass(frozen=True)
class BinaryRequest:
    repository_id: int
    source: str
    workflow_id: int
    run_id: int
    attempt: int
    job_id: int
    role: str
    binary: str
    digest: str
    size: int
    identity: tuple[int, int]


@dataclass(frozen=True)
class RehashedBytes:
    # Must originate from independently authenticated, same-job binary
    # transport, not the candidate summary or the trace parser. Synthetic
    # callback fixtures only until that provider exists.
    identity: BinaryRequest
    data: bytes


def canonical(value):
    return json.dumps(asdict(value), sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def exact(value, expected):
    # Value equality alone aliases Python floats, integers and bools.
    def typed(a, b):
        if type(a) is not type(b):
            return False
        if isinstance(a, dict):
            return a.keys() == b.keys() and all(typed(a[k], b[k]) for k in a)
        if isinstance(a, (tuple, list)):
            return len(a) == len(b) and all(typed(x, y) for x, y in zip(a, b))
        return a == b
    return type(value) is type(expected) and typed(asdict(value), asdict(expected))


def named(value):
    return isinstance(value, str) and IDENT.fullmatch(value) is not None


def hexed(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def valid_role(role):
    require(type(role) is Role and isinstance(role.name, str)
            and ROLE.fullmatch(role.name) and role.host in HOSTS
            and role.backend in {"Vulkan", "Metal"}
            and (role.host, role.backend) in {
                ("x86_64-unknown-linux-gnu", "Vulkan"),
                ("aarch64-apple-darwin", "Metal")}
            and type(role.selector) is tuple and bool(role.selector)
            and all(isinstance(s, str) and s and "\x00" not in s for s in role.selector),
            "invalid reviewed native role identity")
    require(type(role.binaries) is tuple and bool(role.binaries)
            and all(type(b) is Binary and named(b.name) and named(b.package)
                    and b.kind in {"lib", "test"} and b.status in {"listed", "skipped"}
                    and (b.name == b.package if b.kind == "lib" else b.name.startswith(b.package + "::"))
                    and hexed(b.source_blob, HEX40)
                    and type(b.features) is tuple and all(named(f) for f in b.features)
                    and tuple(sorted(set(b.features))) == b.features for b in role.binaries)
            and tuple(sorted({b.name for b in role.binaries})) ==
            tuple(b.name for b in role.binaries), "invalid reviewed binary inventory")
    binaries = {b.name for b in role.binaries if b.status == "listed"}
    require(type(role.cases) is tuple and bool(role.cases)
            and all(type(c) is tuple and len(c) == 4 and c[0] in binaries
                    and named(c[1]) and type(c[2]) is bool
                    and c[3] in {"", "ignored", "expression"} for c in role.cases)
            and any(c[3] == "" for c in role.cases)
            and tuple(sorted({(c[0], c[1]) for c in role.cases})) ==
            tuple((c[0], c[1]) for c in role.cases), "invalid reviewed named test inventory")
    require(type(role.inner) is tuple and all(named(n) for n in role.inner)
            and len(set(role.inner)) == len(role.inner)
            and type(role.capabilities) is tuple
            and all(type(c) is tuple and len(c) == 4 and c[0] in role.inner
                    and type(c[1]) is bool and type(c[2]) is bool and c[1] == c[2]
                    and c[3] == ("numeric_complete" if c[2] else "feature_unavailable")
                    for c in role.capabilities)
            and len({c[0] for c in role.capabilities}) == len(role.capabilities)
            and tuple(n for n in role.inner if n in {c[0] for c in role.capabilities}) ==
            tuple(c[0] for c in role.capabilities), "invalid reviewed inner or capability contract")


def valid_job(policy):
    require(type(policy) is NativeJob and positive(policy.repository_id)
            and hexed(policy.source, HEX40) and positive(policy.workflow_id)
            and isinstance(policy.name, str) and bool(policy.name)
            and type(policy.inputs) is Inputs, "invalid reviewed native job")
    inputs = policy.inputs
    require(all(hexed(v, HEX40) for v in (inputs.tree, inputs.workflow_blob, inputs.provider))
            and all(hexed(v, HEX64) for v in (
                inputs.lock_sha256, inputs.config_sha256, inputs.registration_sha256,
                inputs.toolchain_sha256, inputs.parser_sha256))
            and type(policy.roles) is tuple
            # evidence.json + domain.json + one list/trace pair per role.
            and 1 <= len(policy.roles) <= (MAX_FILES - 2) // 2,
            "invalid reviewed native input identity")
    for role in policy.roles:
        valid_role(role)
    require(len({r.name for r in policy.roles}) == len(policy.roles)
            and len({r.selector for r in policy.roles}) == len(policy.roles)
            and len({(r.host, r.backend) for r in policy.roles}) == 1,
            "invalid reviewed native job role separation")


def valid_binding(binding):
    return (type(binding) is Binding and named(binding.name)
            and hexed(binding.before, HEX64) and hexed(binding.after, HEX64) and binding.after == binding.before
            and type(binding.before_identity) is tuple and len(binding.before_identity) == 2
            and type(binding.after_identity) is tuple and len(binding.after_identity) == 2
            and all(type(n) is int and n >= 0 for n in (*binding.before_identity, *binding.after_identity))
            and binding.before_identity[1] > 0 and binding.before_identity == binding.after_identity
            and positive(binding.size) and binding.size <= MAX_BINARY)


def fixture_domain_digest(target, qualification, run, job, files, policy, parse, read_binary=None):
    """Explicit synthetic seam; uncalled and cannot grant production trust.

    Caller must be the existing exact-job artifact adapter. The future pinned
    parser must independently interpret source/toolchain/selector, trace and
    before/after native binary facts from *raw* files (not a self-asserted
    summary). External binary rehash must be independently authenticated.
    With no such provider available this always holds, never falls back.
    """
    valid_job(policy)
    validate_target(target)
    validate_run(run, target, qualification.workflow, target.branch, qualification.events)
    require(policy.repository_id == target.repository_id and policy.source == target.source
            and policy.workflow_id == qualification.workflow.id
            and run.get("event") in {"push", "workflow_dispatch"}
            and run.get("status") == "completed" and run.get("conclusion") == "success"
            and job.get("name") == policy.name
            and all(positive(job.get(k)) for k in ("id", "run_id", "run_attempt"))
            and job["run_id"] == run["id"] and job["run_attempt"] == run["run_attempt"]
            and job.get("head_sha") == target.source
            and job.get("status") == "completed" and job.get("conclusion") == "success",
            "foreign or unqualified official native job identity")
    # Exact job steps are independently authenticated by verify_native_evidence.
    policies = [p for p in qualification.jobs if p.name == job["name"]]
    require(len(policies) == 1
            and all(positive(s.get("number")) and s.get("status") == "completed" for s in job["steps"])
            and tuple((s["number"], s["name"], s.get("conclusion")) for s in job["steps"]) ==
            policies[0].steps, "unreviewed native job steps")
    expected_files = {"domain.json"} | {r.name + ending for r in policy.roles
                                         for ending in ("-list.json", "-trace.log")}
    require(set(files) == expected_files
            and all(type(data) is bytes and bool(data) for data in files.values()),
            "wrong authenticated native role-file inventory")
    require(read_binary is not None, "HOLD: independent native binary verification unavailable")
    observed = parse(files)
    require(type(observed) is Observation
            and all(positive(n) for n in (observed.repository_id, observed.workflow_id,
                                         observed.run_id, observed.attempt, observed.job_id))
            and (observed.repository_id, observed.source, observed.workflow_id,
                 observed.run_id, observed.attempt, observed.job_id) ==
            (target.repository_id, target.source, qualification.workflow.id,
             run["id"], run["run_attempt"], job["id"])
            and exact(observed.inputs, policy.inputs)
            and type(observed.roles) is tuple and len(observed.roles) == len(policy.roles),
            "foreign observed native source or role identity")
    seen = set()
    for reviewed, actual in zip(policy.roles, observed.roles):
        require(type(actual) is ObservedRole, "wrong observed native role type")
        valid_role(actual.projection)
        require(exact(actual.projection, reviewed)
                and actual.list_sha256 == hashlib.sha256(files[reviewed.name + "-list.json"]).hexdigest()
                and actual.trace_sha256 == hashlib.sha256(files[reviewed.name + "-trace.log"]).hexdigest()
                and type(actual.bindings) is tuple and all(valid_binding(b) for b in actual.bindings)
                and tuple(b.name for b in actual.bindings) == tuple(b.name for b in reviewed.binaries),
                "unreviewed native inventory, role, feature, capability or binary identity")
        for binding in actual.bindings:
            require(binding.before_identity not in seen, "native binary reused across distinct roles")
            seen.add(binding.before_identity)
            request = BinaryRequest(target.repository_id, target.source, qualification.workflow.id,
                                    run["id"], run["run_attempt"], job["id"], reviewed.name,
                                    binding.name, binding.before, binding.size, binding.before_identity)
            proof = read_binary(request)
            require(type(proof) is RehashedBytes and exact(proof.identity, request)
                    and type(proof.data) is bytes and len(proof.data) == request.size
                    and hashlib.sha256(proof.data).hexdigest() == request.digest,
                    "HOLD: independent same-role native executable bytes differ or missing")
    # The existing adapter additionally seals the official ZIP and log hashes.
    return hashlib.sha256(canonical(observed)).hexdigest()
