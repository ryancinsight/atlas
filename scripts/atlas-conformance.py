#!/usr/bin/env python3
"""Scripted conformance scan: the mechanical form of the AGENTS.md debt classes.

AGENTS.md `engineering_gates` (lint floor) mandates a scripted scan that
enumerates every measured debt class per repo and holds the counts under a
non-increasing ratchet; until now the recorded baseline (backlog
ATLAS-HYGIENE-BASELINE-001) came from ad-hoc greps with no committed
instrument. This script is that instrument. Beyond the eleven recorded
classes it covers the mechanically checkable rules that previously had no
enforcement: line-ending policy (`.gitattributes`), committed nextest
budgets, `[workspace.lints]` inheritance, sleep-synced tests, commented-out
code, repo-local target forks, and alias re-export shims.

Heuristics are deliberately simple and stable — the ratchet compares this
instrument against itself, so consistency outranks per-class perfection;
changing a detector regenerates the baseline in the same change (generator
contract, AGENTS.md architecture_scoping).

Workflow files are additionally checked for structural validity, not just
string hygiene: a workflow that does not parse as YAML — or that repeats a
mapping key like `name:` — is rejected by GitHub Actions, so it is counted
as `workflow_malformed_yaml` rather than silently passing the substring
scans. This is the class that lets a duplicate `name:` key reach a shared
release pipeline, which is the downstream cost this class exists to avoid.

A large `LaneKernel::call` body that is not `#[inline(always)]` is counted
as `lane_kernel_uninlined`. The `#[runtime_dispatch]` expansion inlines the
feature-carrying helper into a *small* body but declines for a large one, so
the body codegens at the baseline ISA — the ~30x cost hermes
`HS-VECTORIZE-LARGE-KERNEL-2026-08-28` documents. The detector is a
line-count heuristic over the body; it is the mechanized form of the manual
brace-match census so the class cannot be reintroduced silently.

Modes:
    report      per-repo x per-class table (default)
    generate    write scripts/conformance-baseline.json from the clean HEAD
                revision (or the live tree with --worktree)
    check       re-scan and fail (exit 1) on any per-repo class increase
                over the committed baseline; decreases print as tightening
                candidates for a baseline update in the same change. With
                --json, emit an object containing the scan results,
                regressions, tightenings, the classes held out of the
                comparison (`not_gated`), and the stores that were missing or
                shallow (`incomplete_stores`), without human-readable lines.

A class whose count depends on which object stores the scan has is the one
exception to the ratchet: `unresolved_references` resolves cited hashes
against the history of the root and every registered member, so wherever one
of them is missing or shallow -- a member's own pull-request checkout above
all -- `check` reports its count on a `NOT GATED` line instead of comparing
it. The umbrella `atlas-conformance` job holds every member's full history
and gates it.

Run from anywhere: paths are anchored to this file's parent repository.
The default scan requires a clean checkout whose provider gitlinks match the
requested root revision. Use --worktree only for an intentional dirty-tree
audit; such a result is not a reproducible gate input. Both modes require every
registered provider checkout to be materialized so an empty gitlink directory
cannot be mistaken for a zero-debt repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import tomllib
from concurrent.futures import ThreadPoolExecutor
from enum import Enum
from pathlib import Path

try:
    import yaml as _yaml
except ImportError:  # pragma: no cover - optional for environments without PyYAML
    _yaml = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_git_process import (
    GitProcessError,
    archive,
    execute as execute_git,
    extract_archive,
)
from atlas_stack import (
    ROOT, WORKTREE_BOUND, canonical_lane, registered_member_names,
    staleness_note,
)
from atlas_scattered_containers_classify import VEC_VEC
from lockfile import GitUnavailable, locked_package_records, read_blobs

GIT_TIMEOUT_SECONDS = 60
ARCHIVE_TIMEOUT_SECONDS = 120
FETCH_TIMEOUT_SECONDS = 120


def _load_sibling(name: str, module: str):
    """Import a sibling script whose file name is not an identifier."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        module, Path(__file__).resolve().parent / name
    )
    assert spec is not None and spec.loader is not None
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[module] = loaded
    spec.loader.exec_module(loaded)
    return loaded


# PM-board line budget and tracked-image byte budget: hard gates at the
# member (scripts/atlas-artifact-budget.py in pre-push and CI), measured here
# fleet-wide so the meta board sees the counts and the ratchet refuses growth.
artifact_budget = _load_sibling("atlas-artifact-budget.py", "atlas_artifact_budget")
board_lint = _load_sibling("atlas-board-lint.py", "atlas_board_lint")

try:
    from atlas_architecture_test import (
        BALANCE_DOMAINS as _BALANCE_DOMAINS,
        CLOSURE_DOMAINS as _CLOSURE_DOMAINS,
        MEMBER_BALANCE_DOMAINS as _MEMBER_BALANCE_DOMAINS,
        classify_edge as _classify_balance_edge,
        classify_member_edge as _classify_balance_member_edge,
        Edge as _BalanceEdge,
    )
except ImportError:  # pragma: no cover - the rule module ships with this script
    _BALANCE_DOMAINS = frozenset()
    _CLOSURE_DOMAINS = frozenset()
    _MEMBER_BALANCE_DOMAINS = frozenset()
    _classify_balance_edge = None
    _classify_balance_member_edge = None
    _BalanceEdge = None

BASELINE = ROOT / "scripts" / "conformance-baseline.json"

PRUNE_DIRS = {
    ".git", "worktrees", "__pycache__", "node_modules", ".claude", "book",
    ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox", ".nox", ".venv",
    "venv", "_atlas",
    # The reusable member conformance workflow checks out Atlas beside the
    # member at `_atlas`; it is gate tooling, never member source content.
    # Ad-hoc diagnostic workspaces (`fn main()` programs run by hand, not on
    # CI). Carrying them as production code would inflate `print_dbg` and
    # related classes by diagnostic `println!` calls that the ratchet cannot
    # otherwise distinguish from library output. RITK and Hermes hold one;
    # exclude by convention.
    "scratch",
}
TEST_PATH_PARTS = {"tests", "benches", "examples", "fuzz"}


def _is_testish_path_part(part: str) -> bool:
    """True for a path component naming test code.

    Beyond the canonical directories, sidecar modules follow the
    `<module>_tests` convention in both forms the stack uses: the file
    (`cfft_tests.rs`) and the directory holding such files
    (`apollo-fft/src/lib_tests/`). A cfg-gated `mod lib_tests;` is the same
    kind of test sidecar as a cfg-gated `mod tests;`, and its println!s are
    test output, not library output.
    """
    return part in TEST_PATH_PARTS or part.endswith("_tests")

SANCTIONED_ROOT = {
    "README.md", "README", "CHANGELOG.md", "LICENSE", "LICENSE.md",
    "LICENSE-MIT", "LICENSE-APACHE", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md",
    "AGENTS.md", "CLAUDE.md", "GEMINI.md", "copilot-instructions.md",
    "backlog.md", "checklist.md", "gap_audit.md",
    "Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "rustfmt.toml",
    # A build script is cargo-required root layout like the manifest, not
    # sprawl: members use it to emit `rustc-check-cfg` for toolchain-gated
    # cfgs (e.g. themis/melinoe `nightly_tls_active`).
    "build.rs",
    "clippy.toml", "deny.toml", "book.toml", "pyproject.toml",
    ".gitignore", ".gitattributes", ".gitmodules", ".git-blame-ignore-revs",
    ".envrc", ".git",
    "Makefile", "justfile", "pytest.ini", ".check_mdbook_links_allowlist",
    # Committed budget state a committed script reads, the same genre as the
    # mdbook link allowlist: `lockfile.py` bounds a member's provider-source
    # count against it, and reports the bound as unbounded where it is absent.
    ".provider-identity-baseline",
}

# The Metis and RITK manifest-driven applications declare their executables
# and explicit resources at the repository root, alongside Cargo.toml.
APPLICATION_MANIFEST_ROOT = frozenset({"metis.json"})
REPOSITORY_SANCTIONED_ROOT = {
    "metis": APPLICATION_MANIFEST_ROOT,
    "ritk": APPLICATION_MANIFEST_ROOT,
}


def sanctioned_root_names(repo: Path, member: str | None = None) -> set[str]:
    """Return root configuration names sanctioned for one repository.

    `member` names the stack member when the caller knows it. The directory
    basename is only a proxy for that -- true under `repos/<name>`, false for
    an export or any checkout whose directory is named something else -- and
    the allowance has to follow the member, not where its files happen to sit.
    """
    key = (member or repo.name).casefold()
    return SANCTIONED_ROOT | REPOSITORY_SANCTIONED_ROOT.get(key, frozenset())

# A submodule's `.git` is a gitlink *file*, not a directory, so it would
# otherwise be counted as unfiled root sprawl in every member repository.

# Stacked attributes may carry comment lines between them — apollo declares
# `#[cfg(test)]`, a five-line rationale, then `#[cfg(not(miri))] mod
# retained_footprint;` — so the run of "further attributes" admits `//`
# lines; without that the sidecar scanned as production and its report
# `println!`s counted as library output.
CFG_TEST_MOD = (
    r"#\[cfg\(\s*(?:all\(\s*)?test\b[^\]]*\]\s*"   # #[cfg(test)] / #[cfg(all(test, ...))]
    r"(?:(?:#\[[^\]]*\]|//[^\n]*)\s*)*"             # further attributes and comment lines
    r"(?:pub(?:\([^)]*\))?\s+)?mod\s+{stem}\s*;"    # [pub] mod <stem>;
)
CFG_TEST_MOD_ALL = re.compile(
    r"#\[cfg\(\s*(?:all\(\s*)?test\b[^\]]*\]\s*"
    r"(?P<attrs>(?:(?:#\[[^\]]*\]|//[^\n]*)\s*)*)"
    r"(?:pub(?:\([^)]*\))?\s+)?mod\s+(?P<stem>[A-Za-z_][A-Za-z0-9_]*)\s*;"
)

TYPE_NAME = re.compile(r"(?:^|_)(?:f16|bf16|f32|f64|u8|u16|u32|u64|i8|i16|i32|i64)(?:_|$)")
# Conversion-lattice methods name their *target* type (`F16::to_f32`,
# `Bf16::from_f32`): the receivers differ per type and the shared math already
# lives in the const-generic kernel, so no single generic entry point exists
# to consolidate them into. Exempting exactly these names keeps the class
# aimed at real clones (`process_f32`, `widen_f16`). A duplicated conversion
# body hiding under one of these names would escape the count; review watches
# this spot on change.
CONVERSION_METHOD = re.compile(
    r"^(?:to|from)_(?:f16|bf16|f32|f64|u8|u16|u32|u64|i8|i16|i32|i64)$"
)


def _is_type_suffixed_clone(name: str) -> bool:
    """Whether a function name marks a per-type clone worth counting."""
    return (
        TYPE_NAME.search(name) is not None
        and CONVERSION_METHOD.fullmatch(name) is None
    )
FN_DEF = re.compile(r"\bfn\s+(\w+)")
WORKSPACE_LINTS_TABLE = re.compile(
    r"(?m)^\s*\[workspace\.lints(?:\.[^\]]+)?\]\s*$"
)
# `is_none()` is not counted: an `Option` carries no value in `None`, so
# asserting absence is the complete value assertion (`assert_eq!(x, None)`
# needs `PartialEq` for nothing). `is_ok()`/`is_some()` hide the value and
# `is_err()` hides the variant; those are the existence-only forms.
# The condition must be the whole of the assertion, not one term of it:
# `assert!(classified[i] || map.is_some(), ...)` asserts a real property
# (every point is a C-point or a mapped F-point) and was counted as
# existence-only because the prefix pattern swallowed the disjunction.
# Excluding the boolean and comparison operators keeps the receiver
# expression and rejects compound predicates.  The same rule applies on the
# right: the call must be followed by the closing paren or the message
# argument, never a trailing `&&`/`||`/comparison that turns it into one
# term of a larger predicate (`assert!(a.is_ok() && b)`).
EXISTENCE_ONLY = re.compile(
    r"assert!\s*\(\s*[^();&|=<>]{0,120}\.is_(?:ok|err|some)\s*\(\s*\)"
    r"\s*(?:,\s*[^();]*)?\s*\)"
)
PRINT_DBG = re.compile(r"\b(?:println!|eprintln!|print!|eprint!|dbg!)")
# `println!("cargo:...")` is the canonical Cargo build-script protocol: it
# is the *required* way to emit build instructions (rerun-if-changed,
# rustc-cfg, rustc-link-arg, etc.) from a `build.rs` file.  Counting it as
# production print debt is a false positive — the directive cannot be
# removed without breaking the build.  The scanner exempts these writes
# only inside files named `build.rs`.
CARGO_PROTOCOL_PRINT = re.compile(r'\bprintln!\s*\(\s*"cargo:')
SLEEP = re.compile(r"(?:thread|time)::sleep\b")
MARKER = re.compile(r"\b(?:TODO|FIXME|HACK|XXX)\b")
REEXPORT_SHIM = re.compile(r"\bpub\s+use\s+([^;]*?)\bas\s+\w+\s*;")
# A workspace facade -- `pub use consus_hdf5 as hdf5;` in the umbrella crate
# -- matches the same syntax as an alias shim and is not one. It maps a
# sibling crate onto the module path the umbrella publishes
# (`consus::hdf5`), which is the crate's public structure, not a second name
# for a concept. The prohibition in AGENTS.md is about aliases that simulate
# domain separation, hide a boundary mistake, preserve an obsolete name, or
# create a parallel mental model; a facade does none of those. Counting them
# made the class unreachable: 15 of 40 fleet-wide sites were facades, so the
# ratchet could never hold it at zero however much real aliasing was removed.
# The other 25 -- `EdgeKind as EdgeType`, `Error as StateManagementError`,
# `eunomia::RealField as Scalar` -- are the defect this class exists to count.
FACADE_REEXPORT = re.compile(r"^[a-z][a-z0-9]*_[a-z0-9_]*$")


def reexport_shims(text: str) -> int:
    """Alias re-exports, excluding umbrella-crate facades."""
    return sum(
        1
        for path in REEXPORT_SHIM.findall(text)
        if not FACADE_REEXPORT.fullmatch(path.strip())
    )

# Code-shaped, not keyword-led: `// for all k1 in 0..n1`, `// let a NaN in
# the first chunk`, `// asserted where they are built`, and `// for this: an
# ISA minimum` are prose that begins with a Rust keyword, and the previous
# keyword-prefix form counted twelve such comments across apollo and hermes
# as commented-out code (ATLAS-RATCHET-REGRESSIONS-2026-09-02). Each
# alternative now demands the syntax that follows the keyword in code.
COMMENTED_CODE = re.compile(
    r"^\s*//\s?(?:"
    r"let\s+(?:mut\s+)?[A-Za-z_]\w*\s*(?::|=)"                     # let x = / let x:
    r"|fn\s+[A-Za-z_]\w*\s*[<(]"                                    # fn name(
    r"|use\s+[\w:]+(?:::\{|::\*|;)"                                 # use a::b;
    r"|pub(?:\([^)]*\))?\s+(?:fn|struct|enum|mod|use|const|static|type|trait)\b"
    r"|impl(?:<[^>]*>)?\s+[A-Za-z_][^{]*\{\s*$"                      # impl Foo for Bar {
    r"|match\s+[^{]+\{\s*$"                                         # match x {
    r"|if\s+(?:let\s+)?[^{]+\{\s*$"                                 # if cond {
    r"|for\s+(?:&(?:mut\s+)?)?(?:[A-Za-z_]\w*|\([^)]*\))\s+in\s"  # for i in
    r"|while\s+[^{]+\{\s*$"                                         # while cond {
    r"|struct\s+[A-Za-z_]\w*\s*[{<(;]"                              # struct Foo {
    r"|enum\s+[A-Za-z_]\w*\s*[{<]"                                  # enum Foo {
    r"|return\b[^;]*;\s*$"                                           # return x;
    r"|assert(?:_eq|_ne)?!\s*\("                                     # assert!(
    r")"
)
# Rust use trees contain identifiers, paths, braces, wildcards and aliases.
# The semicolon terminates the entire item, including nested groups.
MANIFEST_USE = re.compile(
    r"(?<![\w#])(?:pub(?:\s*\(\s*(?:crate|self|super|in\s+[\w:#\s]+)\s*\))?\s+)?"
    r"use\b(?P<tree>[\w$#:{},*\s]+);"
)
USE_TREE_TOKEN = re.compile(r"::|r#[^\W\d]\w*|\$crate\b|[^\W\d]\w*|[^\s]")
MANIFEST_PASSTHROUGH = re.compile(
    r"^\s*(?:$|//|#\[|#!\[|pub\s+mod\b|mod\b"
    r"|pub\(crate\)\s+mod\b|extern\s+crate\b|\}|\{)"
)

CLASSES = [
    "oversized_files", "manifest_implementation", "unwrap_production",
    "allow_sites", "print_dbg", "existence_only_assertions",
    "type_suffixed_fns", "junk_drawer_modules", "missing_deny_docs",
    "root_sprawl", "root_sprawl_untracked",
    "markers", "reexport_shims", "sleep_synced_tests",
    "commented_out_code", "target_forks", "gitattributes_missing",
    "nextest_budget_missing", "nextest_retries_nonzero",
    "workspace_lints_missing",
    "member_namespace_pollution", "tag_pinned_actions",
    "workflow_missing_timeout", "workflow_missing_permissions",
    "workflow_malformed_yaml", "pull_request_target_use",
    "missing_cargo_lock", "orphan_modules",
    "seqcst_production", "crate_level_allows", "excess_worktrees",
    "worktrees_outside_lane_root", "detached_lanes",
    "lane_kernel_uninlined", "toolchain_request_overridden",
    "default_branch_cancel_in_progress", "substrate_contract_violations",
    "balance_domain_edges", "bare_git_dependency",
    "cache_retention_policy_missing", "crlf_stored_blobs",
    "member_gate_versions", "member_lockfile_copies",
    "pm_lines_over_budget", "oversized_tracked_images",
    "unresolved_references", "second_output_root",
    "board_items_outside_status_set", "board_items_without_anchor",
    "board_items_without_priority", "board_items_without_milestone",
    "board_checklist_files", "ladder_exits_unscoped", "ladder_versions_unbound",
    "ladder_versions_repeated", "ladder_versions_reached",
    "scattered_containers",
    "default_branch_cohort_freeze", "lockfile_duplicate_crates",
]

# The shared build directory routed through the root `.cargo/config.toml`.
# The cache-retention policy must cover this directory by name: a member
# that builds into an unmanaged directory is outside every eviction cadence
# by construction.
TARGET_DIR_SETTING = re.compile(
    r"(?m)^target-dir\s*=\s*[\"']([^\"']+)[\"']"
)


def _hook_contents(data: bytes) -> bytes:
    """Keep line-ending hygiene separate from gate-version drift."""
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _gate_version_count(root: Path, content: Path, members: list[Path]) -> int:
    """Count the owned gate and distinct member versions outside landed history."""
    member_hooks = (member / ".githooks" / "pre-push" for member in members)
    versions = {_hook_contents(hook.read_bytes()) if hook.is_file() else None for hook in member_hooks}
    gate = "scripts/git-hooks/pre-push"
    owned = content / gate
    if not owned.is_file():
        return len(versions)

    versions.discard(_hook_contents(owned.read_bytes()))
    if not versions or not (root / ".git").exists():
        return 1 + len(versions)

    default = "refs/remotes/origin/main"
    ref = execute_git(root, ("show-ref", "--verify", "--quiet", default), timeout=GIT_TIMEOUT_SECONDS)
    if ref.returncode == 1:
        return 1 + len(versions)

    if ref.returncode:
        raise RuntimeError(ref.stderr.decode("utf-8", errors="replace").strip())

    history = git_output(
        "--no-replace-objects", "log", "--format=format:-", "--raw", "--root", "--no-abbrev",
        "--no-renames", "--full-history", "--diff-merges=separate", default, "--", gate, cwd=root,
    )
    blobs = {oid for line in history.splitlines() if line.startswith(":")
             for oid in line.split("\t", 1)[0].split()[2:4] if set(oid) != {"0"}}
    algorithm = git_output("rev-parse", "--show-object-format", cwd=root).strip()

    def recorded(data: bytes) -> bool:
        # Git hashes the object header with the contents; compare IDs without
        # fetching historical blob payloads from blobless checkouts.
        for candidate in (data, data.replace(b"\n", b"\r\n")):
            header = f"blob {len(candidate)}\0".encode("ascii")
            if hashlib.new(algorithm, header + candidate).hexdigest() in blobs:
                return True
        return False

    unknown = {data for data in versions if data is not None and not recorded(data)}
    if unknown:
        try:
            historical = read_blobs(root, sorted(blobs))
        except GitUnavailable as error:
            raise RuntimeError(str(error)) from error
        unknown.difference_update(_hook_contents(raw) for raw in historical.values())
    return 1 + (None in versions) + len(unknown)


# Crate- and module-level `#![allow(...)]`, counted separately from the
# per-item `#[allow(...)]` that `allow_sites` tracks.
#
# These were invisible to the ratchet until 2026-08-18: `allow_sites` counts
# the substring `#[allow(`, and `#![allow(` does not contain it -- the `!`
# breaks the match. So the blanket form, which the lint floor singles out
# ("suppressions are per-site `#[expect(lint, reason = ...)]`, never blanket
# or crate-level"), was the one form nothing measured.
#
# It is its own class rather than folded into `allow_sites` because it is the
# more severe form: an inner attribute silences a lint across every item in
# the module or crate, including code written after it, so it cannot be
# reviewed at the site it affects.
CRATE_LEVEL_ALLOW = re.compile(r"^\s*#!\[allow\(", re.MULTILINE)

# `SeqCst` in shipped code. The ordering rule is that each atomic access
# names the happens-before edge it needs and uses the weakest ordering that
# supplies it. `SeqCst` is the strongest and costliest on every target and is
# rarely the edge actually required, so it is not banned but should be a
# recorded decision rather than a default -- which a ratchet at the current
# count enforces. Test code is excluded: `SeqCst` on a drop counter costs
# nothing and proves nothing.
SEQCST = re.compile("SeqCst")

# Inline-table dependency declarations (`name = { ... }`), scanned for the
# bare-git class below.
INLINE_TABLE_DEP = re.compile(r"(?m)^[ \t]*[A-Za-z0-9_\-]+[ \t]*=\s*\{[^}]*\}")


def count_bare_git_dependencies(manifest: str) -> int:
    """Count git dependencies with neither a version requirement nor a rev pin.

    Cargo freezes such a dependency at whatever revision resolved first, and
    no requirement will ever move it -- see ATLAS-BARE-GIT-PIN-STALENESS
    -2026-09-08: helios's `eunomia = { git = ... }` sat at a revision
    predating `eunomia-derive`, and the resulting `cannot find derive macro
    Pod` read as an upstream defect while the provider crate was absent from
    the lock entirely. A `rev =` pin is not counted: it is the sanctioned
    quarantine form (pin discipline requires its removal trigger in a
    comment beside it), deliberate width, not neglect. Table-style
    `[dependencies.x]` declarations are not scanned; inline tables are the
    house form in every member manifest.
    """
    total = 0
    for match in INLINE_TABLE_DEP.finditer(manifest):
        body = match.group(0)
        if not re.search(r"\bgit\s*=", body):
            continue
        if re.search(r"\bversion\s*=", body) or re.search(r"\brev\s*=", body):
            continue
        total += 1
    return total

MOD_DECL = re.compile(r"\bmod\s+(r#[A-Za-z_][A-Za-z0-9_]*|[A-Za-z_][A-Za-z0-9_]*)\s*[;{]")
PATH_ATTR = re.compile(
    r"#\[\s*path\s*=\s*\"([^\"]+)\"\s*\]"
    r"(?:\s*(?:\#\[[^\]]*\]|//[^\n]*))*"
    r"\s*(?:pub(?:\([^)]*\))?\s*)?$"
)
INCLUDE_PATH = re.compile(
    r"include!\s*\(\s*(?:concat!\s*\(.*?['\"](?P<concat>[^'\"]+\.rs)['\"]|"
    r"['\"](?P<relative>[^'\"]+\.rs)['\"])",
    re.DOTALL,
)

SHA_PIN = re.compile(r"^\s*(?:-\s+)?uses:\s*[^\s@#]+@([A-Za-z0-9._/-]+)", re.MULTILINE)


def _yaml_loader():
    """Build a PyYAML SafeLoader that rejects duplicate mapping keys.

    GitHub Actions rejects a workflow with two `name:` keys even though stock
    ``yaml.safe_load`` accepts it (last one wins). Adding a duplicate-key
    constructor makes the detector fail the same way the runner does, so a
    malformed workflow cannot reach a shared release pipeline. Returns ``None``
    when PyYAML is not installed, in which case the scan cannot parse the file
    and treats it as unverifiable.
    """
    if _yaml is None:
        return None

    class UniqueKeyLoader(_yaml.SafeLoader):
        pass

    def _no_duplicate_keys(loader, node):
        mapping = {}
        for key_node, _value_node in node.value:
            key = loader.construct_object(key_node, deep=True)
            if key in mapping:
                raise ValueError(
                    f"duplicate key {key!r} (line {mapping[key]} and "
                    f"line {key_node.start_mark.line + 1})"
                )
            mapping[key] = key_node.start_mark.line + 1
        return _yaml.SafeLoader.construct_mapping(loader, node)

    UniqueKeyLoader.add_constructor(
        _yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicate_keys
    )
    return UniqueKeyLoader


def workflow_yaml_is_valid(text: str) -> bool:
    """True when a workflow parses as YAML with no duplicate mapping keys.

    Returns True for a file PyYAML is absent to parse (the callers treat an
    unverifiable file as clean; only a *provably* malformed file is a defect),
    which keeps the ratchet from counting a missing dependency as debt.
    """
    loader = _yaml_loader()
    if loader is None:
        return True
    try:
        _yaml.load(text, Loader=loader)
    except Exception:
        return False
    return True


def workflow_triggers(text: str) -> set[str] | None:
    """The workflow's declared trigger event names, or None when unparseable.

    PyYAML's YAML 1.1 resolver parses the bare top-level key ``on:`` as the
    boolean ``True`` rather than the string ``"on"``, so both are checked. A
    string, list, or mapping of triggers normalizes to a set of event names.
    Returns None when PyYAML is unavailable, the file does not parse, or the
    document is not a mapping, so callers fall back to conservative text
    matching for a file this cannot verify (mirrors workflow_yaml_is_valid).
    """
    loader = _yaml_loader()
    if loader is None:
        return None
    try:
        doc = _yaml.load(text, Loader=loader)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None
    trigger = doc.get("on", doc.get(True))
    if trigger is None:
        return set()
    if isinstance(trigger, str):
        return {trigger}
    if isinstance(trigger, list):
        return {str(item) for item in trigger}
    if isinstance(trigger, dict):
        return {str(key) for key in trigger}
    return set()


def is_reusable_workflow_caller(text: str) -> bool:
    """Return whether a workflow delegates all jobs to reusable workflows.

    GitHub does not allow ``timeout-minutes`` on a job that uses a reusable
    workflow. The called workflow owns the effective job bounds, so treating a
    pure caller as an unbounded local job creates a false conformance defect.
    Mixed workflows remain subject to the local timeout check.
    """
    return (
        bool(re.search(r"(?m)^jobs:\s*$", text))
        and bool(re.search(r"(?m)^\s+uses:\s+\S+/.github/workflows/\S+@\S+", text))
        and not re.search(r"(?m)^\s+runs-on:\s*", text)
        and not re.search(r"(?m)^\s+steps:\s*", text)
    )


TOOLCHAIN_REQUEST = re.compile(r'(?m)^\s+toolchain:\s*"?([0-9][0-9.]*)"?\s*$')
JOB_KEY = re.compile(r"(?m)^(?=  [A-Za-z_-]+:\s*$)")
PINNED_CHANNEL = re.compile(r'(?m)^\s*channel\s*=\s*"([^"]+)"')


def pinned_channel(repo: Path) -> str | None:
    """The committed `rust-toolchain.toml` channel, or None when there is none."""
    pin = repo / "rust-toolchain.toml"
    if not pin.is_file():
        return None
    match = PINNED_CHANNEL.search(pin.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def same_release(requested: str, pinned: str) -> bool:
    """`1.95` names every 1.95.x; a host-qualified pin compares on its version."""
    pinned_version = pinned.split("-", 1)[0]
    wanted = requested.rstrip(".").split(".")
    return pinned_version.split(".")[: len(wanted)] == wanted


PUSH_TRIGGER = re.compile(r"(?ms)^on:.*?(?=^\S)")
UNCONDITIONAL_CANCEL = re.compile(r"(?m)^\s+cancel-in-progress:\s*true\s*$")


def cancels_default_branch_runs(text: str) -> bool:
    """A default-branch `push` trigger with an unconditional `cancel-in-progress: true`.

    GitHub supersedes a *pending* run in a shared concurrency group whatever
    the flag says, so a shared per-ref group on the default branch lets each
    merge cancel the previous merge's verification under runner starvation.
    The conforming form keys default-branch runs on `github.sha` and reserves
    cancellation for pull requests (`cancel-in-progress: ${{ github.event_name
    == 'pull_request' }}`), which this detector does not match.
    """
    trigger = PUSH_TRIGGER.search(text + "\n")
    if trigger is None or not re.search(r"(?m)^\s+push:", trigger.group(0)):
        return False
    return UNCONDITIONAL_CANCEL.search(text) is not None


def count_toolchain_requests_overridden(text: str, pinned: str | None) -> int:
    """Jobs whose install step requests a toolchain the committed pin outranks.

    `dtolnay/rust-toolchain` runs `rustup toolchain install` and `rustup
    default`; a committed `rust-toolchain.toml` ranks above a default, so the
    job compiles with the pinned channel and an MSRV job verifies nothing.
    `RUSTUP_TOOLCHAIN` — at workflow or job level — ranks above the file and
    exempts the job. A request naming the pinned release is not a defect.
    """
    if pinned is None or "jobs:" not in text:
        return 0
    head, _, jobs = text.partition("jobs:")
    if "RUSTUP_TOOLCHAIN" in head:
        return 0
    count = 0
    for block in JOB_KEY.split(jobs):
        if "RUSTUP_TOOLCHAIN" in block:
            continue
        count += sum(
            1 for m in TOOLCHAIN_REQUEST.finditer(block) if not same_release(m.group(1), pinned)
        )
    return count


def count_default_branch_cohort_freezes(text: str) -> int:
    """Count default-branch ``crates-publish-pending.yml`` jobs carrying ``cohort-json``."""
    if "crates-publish-pending.yml@" not in text:
        return 0
    count = 0
    in_jobs = False
    in_pending_job = False
    has_maintenance = False
    has_cohort = False

    def flush() -> None:
        nonlocal count, in_pending_job, has_maintenance, has_cohort
        if in_pending_job and has_cohort and not has_maintenance:
            count += 1
        in_pending_job = False
        has_maintenance = False
        has_cohort = False

    for line in text.splitlines():
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if in_jobs and re.match(r"^  [A-Za-z0-9_-]+:\s*$", line):
            flush()
        elif in_jobs and line and not line[0].isspace() and not line.startswith("#"):
            flush()
            in_jobs = False
        elif in_jobs and "crates-publish-pending.yml@" in line:
            in_pending_job = True
        elif in_pending_job and re.match(r"^\s+maintenance-branch:", line):
            has_maintenance = True
        elif in_pending_job and re.match(r"^\s+cohort-json:", line):
            has_cohort = True
    flush()
    return count


def count_lockfile_duplicate_crates(lock_path: Path) -> int:
    """Count crate names appearing at more than one version in a root ``Cargo.lock``."""
    if not lock_path.is_file():
        return 0
    try:
        records = locked_package_records(lock_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return 0
    versions: dict[str, set[str]] = {}
    for pkg in records:
        name = pkg.get("name")
        version = pkg.get("version")
        if isinstance(name, str) and isinstance(version, str):
            versions.setdefault(name, set()).add(version)
    return sum(1 for vers in versions.values() if len(vers) > 1)


def scan_workflows(repo: Path, c: dict[str, int]) -> None:
    """Workflow-hygiene classes (engineering_gates): SHA pins, bounds, tokens."""
    wf_dir = repo / ".github" / "workflows"
    if not wf_dir.is_dir():
        return
    pinned = pinned_channel(repo)
    for wf in sorted(wf_dir.iterdir()):
        if wf.suffix not in (".yml", ".yaml"):
            continue
        text = wf.read_text(encoding="utf-8", errors="replace")
        c["toolchain_request_overridden"] += count_toolchain_requests_overridden(text, pinned)
        if cancels_default_branch_runs(text):
            c["default_branch_cancel_in_progress"] += 1
        c["default_branch_cohort_freeze"] += count_default_branch_cohort_freezes(text)
        c["tag_pinned_actions"] += sum(
            1 for m in SHA_PIN.finditer(text)
            if not re.fullmatch(r"[0-9a-f]{40}", m.group(1))
        )
        if "timeout-minutes" not in text and not is_reusable_workflow_caller(text):
            c["workflow_missing_timeout"] += 1
        if "permissions:" not in text:
            c["workflow_missing_permissions"] += 1
        if not workflow_yaml_is_valid(text):
            c["workflow_malformed_yaml"] += 1
        triggers = workflow_triggers(text)
        if triggers is None:
            if "pull_request_target" in text or "workflow_run" in text:
                c["pull_request_target_use"] += 1
        elif triggers & {"pull_request_target", "workflow_run"}:
            c["pull_request_target_use"] += 1


def is_cargo_target_dir(entry: Path) -> bool:
    """True only for a real cargo build cache, not any dir named `target*`.

    The stack shares one `CARGO_TARGET_DIR`, so a repo-local cargo cache is a
    fork worth failing on. But a name test alone also flags directories that
    merely happen to be called `target` — athena's Pages workflow renders its
    mdBook to `target/book/athena`, which materializes `repos/athena/target`
    holding nothing but HTML. Counting that as a build-cache fork is a false
    positive that would push a repo over its ratchet for output it is
    supposed to produce.

    Cargo stamps every target directory it owns, so the marker is exact
    rather than heuristic: `.rustc_info.json` (and `CACHEDIR.TAG`, which
    cargo also writes) appear only in a cache cargo created.
    This is also why relinking a relocated cache does not clear the fork.
    `Path.exists()` follows an NTFS junction transparently, so a junction at
    `repos/<member>/target` pointing into the shared tree still answers True
    for `.rustc_info.json` and the member re-counts. Moving the cache and
    leaving the per-repo path absent (or empty) is the only state where this
    returns False and the data stays reachable -- the junction step of the
    2026-08-20 relocation was deliberately not executed for that reason.
    """
    if not entry.is_dir() or not entry.name.startswith("target"):
        return False
    markers = (".rustc_info.json", "CACHEDIR.TAG", "debug", "release")
    return any((entry / marker).exists() for marker in markers)


def _is_unmaterialized_checkout(repo: Path) -> bool:
    marker = repo / ".git"
    if not marker.exists():
        return True
    if marker.is_dir():
        return False
    value = marker.read_text(encoding="utf-8", errors="replace").strip()
    if value.startswith("gitdir: archived "):
        return True
    if value.startswith("gitdir:"):
        target = (repo / value.removeprefix("gitdir:").strip()).resolve()
        return not target.exists()
    return False


def untracked_root_names(repo: Path) -> set[str]:
    """Names of root-level files git does not track in `repo`, ignored included.

    An ignored file is untracked too: a `*.pdb` beside a scratch build is this
    checkout's state exactly as an unignored `.mine.patch` is. Listing only
    `--exclude-standard` output left ignored files in neither bucket, so the
    caller counted them as repository-carried and a gitignored debugger symbol
    file raised `root_sprawl` for content no revision contains. Ignored entries
    are listed with `--directory`, which collapses an ignored tree such as
    `target/` to one path instead of enumerating it.

    Empty when `repo` is not a git checkout -- an archived snapshot of a
    recorded revision contains that revision's content by construction, so
    nothing in it is untracked.
    """
    if _is_unmaterialized_checkout(repo) or not (repo / ".git").exists():
        return set()
    names: set[str] = set()
    for extra in ((), ("--ignored", "--directory")):
        try:
            listing = execute_git(
                repo,
                ("ls-files", "--others", "--exclude-standard", *extra),
                timeout=GIT_TIMEOUT_SECONDS,
            )
        except GitProcessError as exc:
            raise RuntimeError(f"cannot list untracked paths in {repo}") from exc
        if listing.returncode != 0:
            detail = listing.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(detail or f"cannot list untracked paths in {repo}")
        output = listing.stdout.decode("utf-8", errors="replace")
        names.update(name for name in output.splitlines() if name and "/" not in name)
    return names


def count_root_sprawl(
    repo: Path, live_repo: Path | None = None, member: str | None = None
) -> tuple[int, int]:
    """Unsanctioned root files, split by whether the repository carries them.

    The first count is the repository's: files a revision contains. The second
    is this checkout's: a scratch patch, a stray log, a downloaded archive --
    real debt to file or delete, but not a statement about repository content,
    and absent from any fresh checkout. Counting them together made the class
    answer differently depending on where it ran.
    """
    live_repo = live_repo or repo
    sanctioned = sanctioned_root_names(repo, member)
    live_sanctioned = sanctioned_root_names(live_repo, member)
    untracked_here = untracked_root_names(repo)
    carried = sum(
        1
        for e in repo.iterdir()
        if e.is_file()
        and e.name not in sanctioned
        and e.name not in untracked_here
    )
    untracked = sum(
        1
        for e in live_repo.iterdir()
        if e.is_file()
        and e.name not in live_sanctioned
        and e.name in untracked_root_names(live_repo)
    )
    return carried, untracked


def linked_worktrees(repo: Path) -> list[Path]:
    """The registration directories under `.git/worktrees/`, one per lane.

    The primary checkout has no entry. Registration is the right thing to
    count: a directory left behind by a removed worktree is not a tree, and a
    tree whose directory was hand-deleted still is one until `git worktree
    prune` runs. Both were present in the stack when this was written.

    Empty when there is nothing to read, so a non-repository contributes no
    violation it cannot substantiate.
    """
    git_dir = repo / ".git"
    # A checkout may expose a real `.git` directory (as athena currently
    # does) instead of the gitdir file used by ordinary submodules. Keep
    # the directory form observable rather than guessing its provenance.
    if not git_dir.is_dir():
        # Submodule — .git is a file; read the actual gitdir
        if git_dir.is_file():
            gitdir_ref = git_dir.read_text(errors="replace").strip()
            if gitdir_ref.startswith("gitdir:"):
                git_dir = (repo / gitdir_ref[len("gitdir:"):].strip()).resolve()
    wt_dir = git_dir / "worktrees"
    if not wt_dir.is_dir():
        return []
    return sorted(entry for entry in wt_dir.iterdir() if entry.is_dir())


def count_excess_worktrees(repo: Path) -> int:
    """Registered working trees beyond [`WORKTREE_BOUND`] (main plus one lane)."""
    return max(0, len(linked_worktrees(repo)) - (WORKTREE_BOUND - 1))


def count_lane_placement(repo: Path) -> tuple[int, int]:
    """(lanes outside the canonical lane roots, lanes on detached HEAD).

    Both generators behind ATLAS-LANE-SPRAWL-222 made exactly these: an A/B
    run left one detached tree per baseline revision under `tmp/`, and an
    audit fanned out `D:/<member>-audit` trees. The lane is read from its
    registration (`gitdir` names `<lane>/.git`, `HEAD` holds a symbolic ref
    unless detached), so a hand-deleted lane still counts until pruned.
    """
    outside = detached = 0
    for entry in linked_worktrees(repo):
        gitdir = (entry / "gitdir").read_text(errors="replace").strip()
        if gitdir and not canonical_lane(Path(gitdir).parent.resolve()):
            outside += 1
        head = entry / "HEAD"
        if head.is_file() and not head.read_text(errors="replace").startswith("ref:"):
            detached += 1
    return outside, detached


# Directories the stack used as a run-output segregation root before
# `output/` was chosen canonical (ATLAS-RUN-OUTPUT-SEGREGATION): `run-output/`
# held 327 MB of duplicate scratch at the stack root, ignored but never
# evicted, because the one committed retention policy
# (`atlas-output-retention.py` / `atlas-output-retention.toml`) only ever
# covered `output/`. Content routed to any of these sits outside every
# eviction cadence exactly as that one did before anyone measured it. All are
# `.gitignore`d, so -- like `target_forks` -- a fresh checkout carries none of
# them; this is host state, not repository content.
SECOND_OUTPUT_ROOT_NAMES = ("run-output", "helios_workflow_output")


def count_second_output_roots(root: Path) -> int:
    """Non-canonical output roots present beside `output/` at the stack root.

    Directory-only: an empty placeholder or a same-named stray file is not
    the debt this counts -- only an actual second tree duplicating the one
    retention policy is.
    """
    return sum(1 for name in SECOND_OUTPUT_ROOT_NAMES if (root / name).is_dir())


def lf_policy_missing(repo: Path) -> int:
    ga = repo / ".gitattributes"
    return 0 if ga.is_file() and "text=auto" in ga.read_text(errors="replace") else 1


def _count_index_crlf(output: str) -> int:
    """Count `i/crlf` and `i/mixed` rows in an `ls-files --eol` listing."""
    return sum(
        1
        for line in output.splitlines()
        # "i/" is the index (stored blob) form; worktree form is "w/".
        if line.startswith("i/crlf") or line.startswith("i/mixed")
    )


# Paths per `ls-files --eol` call: keeps the argument list well below the
# 32,767-character Windows command-line limit at any realistic path length.
EOL_PATHSPEC_BATCH = 200


def _nul_paths(raw: bytes) -> list[str]:
    text = raw.decode("utf-8", errors="surrogateescape")
    return [path for path in text.split("\0") if path]


def _git_listing(
    repo: Path,
    args: tuple[str, ...],
    env: dict[str, str] | None,
    *,
    stdin: bytes | None = None,
    no_match_ok: bool = False,
) -> bytes:
    result = execute_git(
        repo, args, stdin=stdin, env=env, timeout=GIT_TIMEOUT_SECONDS
    )
    # `git grep` exits 1 when nothing matches; any other nonzero is a failure.
    if result.returncode and not (no_match_ok and result.returncode == 1):
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or f"git {args[0]} failed in {repo}")
    return result.stdout


def _count_index_crlf_blobs(
    repo: Path, env: dict[str, str] | None = None
) -> int:
    """`i/crlf` plus `i/mixed` entries of the index `env` selects.

    `ls-files --eol` over a whole index inflates every blob, so a member
    holding large binaries outran the Git deadline (kwavers: 58 s against
    60 s). Both verdicts need a CRLF in a blob git's content check calls
    text, and that check rejects any NUL byte, so the exact `ls-files` query
    runs only on blobs that can pass both:
    - those holding a CR that `grep -I` reads as text;
    - CR-bearing blobs `grep -I` skipped for a `diff` attribute rather than
      a NUL, since attributes do not enter the index verdict.
    Both commands read attributes from the empty tree (`--attr-source`):
    in-tree `binary` attributes would otherwise send every such blob to
    `ls-files`, NUL or not (ritk: 2,925 blobs, 33 s), while the files that
    still apply (`info/attributes`, global) give both the same answer.
    """
    empty_tree = _git_listing(
        repo, ("hash-object", "-t", "tree", "--stdin"), env, stdin=b""
    ).decode("ascii").strip()
    source = f"--attr-source={empty_tree}"
    carriage_return = chr(13)
    grep = (
        source, "grep", "--cached", "-z", "-l", "-F", "-e", carriage_return
    )
    every = set(_nul_paths(_git_listing(repo, grep, env, no_match_ok=True)))
    text = set(_nul_paths(
        _git_listing(repo, (*grep, "-I"), env, no_match_ok=True)
    ))
    skipped = sorted(every - text)
    attributed: set[str] = set()
    if skipped:
        fields = _nul_paths(_git_listing(
            repo,
            (source, "check-attr", "-z", "--stdin", "diff"),
            env,
            stdin=b"".join(
                path.encode("utf-8", errors="surrogateescape") + b"\0"
                for path in skipped
            ),
        ))
        # `-z` output is (path, attribute, value) triples.
        for path, value in zip(fields[::3], fields[2::3]):
            if value not in ("unspecified", "set"):
                attributed.add(path)
    candidates = sorted(text | attributed)
    count = 0
    for start in range(0, len(candidates), EOL_PATHSPEC_BATCH):
        listing = _git_listing(
            repo,
            ("--literal-pathspecs", "ls-files", "--eol", "--",
             *candidates[start:start + EOL_PATHSPEC_BATCH]),
            env,
        )
        count += _count_index_crlf(listing.decode("utf-8", errors="replace"))
    return count


def _crlf_blobs_at_revision(repo: Path, revision: str) -> int:
    """Count stored-CRLF blobs in `revision`'s tree via a temporary index.

    `GIT_INDEX_FILE` points `read-tree`/`ls-files` at a scratch index, so the
    query never touches the checkout's real index and never cares that the
    worktree is behind, ahead, or dirty — exactly the snapshot semantics the
    recorded-revision scan promises.
    """
    fd, index_path = tempfile.mkstemp(prefix="atlas-eol-index-")
    os.close(fd)
    try:
        env = dict(os.environ, GIT_INDEX_FILE=index_path)
        read = execute_git(
            repo,
            ("read-tree", revision),
            env=env,
            timeout=GIT_TIMEOUT_SECONDS,
        )
        if read.returncode:
            detail = read.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(detail or f"cannot read tree {revision}")
        return _count_index_crlf_blobs(repo, env)
    finally:
        try:
            os.unlink(index_path)
        except OSError:
            pass


def count_crlf_stored_blobs(
    repo: Path, live_repo: Path | None = None, revision: str | None = None
) -> int:
    """Tracked text files whose stored blob disagrees with the declared policy.

    A `text=auto eol=lf` policy only helps review when the stored blobs follow
    it; blobs that predate the policy stay CRLF, so the next edit by any
    LF-writing tool turns a small change into a whole-file rewrite. Counted
    from the index (`ls-files --eol`), so it is what a checkout will produce,
    not what the worktree happens to contain right now.
    """
    if lf_policy_missing(repo):
        # Without a policy there is nothing for a blob to contradict; the
        # absence itself is the counted defect (`gitattributes_missing`).
        return 0
    if revision is not None and live_repo is not None:
        # Recorded-revision scan: measure the pinned tree through the live
        # object store. The content path may be an archived snapshot with a
        # `.git` marker that resolves nowhere, and the checkout itself may be
        # at any state — neither may leak into the count.
        return _crlf_blobs_at_revision(live_repo, revision)
    # Worktree scan: measure the checkout directly. Materialized or broken
    # copies whose plumbing cannot answer cannot substantiate the defect, so
    # they contribute none — the same convention as `count_excess_worktrees`.
    if _is_unmaterialized_checkout(repo):
        return 0
    try:
        probe = execute_git(
            repo, ("rev-parse", "--git-dir"), timeout=GIT_TIMEOUT_SECONDS
        )
        if probe.returncode != 0:
            if not (repo / ".git").exists():
                return 0
            detail = probe.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(detail or f"cannot resolve Git directory for {repo}")
        return _count_index_crlf_blobs(repo)
    except GitProcessError as exc:
        raise RuntimeError(f"cannot measure CRLF state in {repo}") from exc


def _child_candidates(owner: Path, name: str, explicit: str | None) -> list[Path]:
    """Files a `mod` declaration in `owner` can resolve to."""
    if explicit:
        # A `#[path]` on a non-inline `mod` resolves against the directory
        # holding the *declaring file*, never against that file's module
        # directory — `#[path = "x.rs"] mod x;` inside `a/b.rs` is `a/x.rs`.
        return [owner.parent / explicit]
    base = owner.parent if owner.name in ("lib.rs", "main.rs", "mod.rs") \
        else owner.with_suffix("")
    file_name = name[2:] if name.startswith("r#") else name
    return [base / f"{file_name}.rs", base / file_name / "mod.rs"]


def _iterdir_or_empty(d: Path):
    """`iterdir` that skips unreadable directories.

    Stale build residue can carry cross-account ACLs (a dead pytest's
    `pytest-cache` denying even reads); the fleet scan measures trees, it
    does not audit their permissions, so an unreadable directory contributes
    nothing instead of aborting the scan.
    """
    try:
        yield from d.iterdir()
    except PermissionError:
        return


def cargo_manifests(repo: Path):
    """Yield Cargo.toml paths under a repo, pruning caches and lanes.

    Mirrors the `rust_files` walker: `target*`, `.git`, mdBook `book`
    output, and lane roots hold no manifests belonging to the scanned tree,
    and crawling them (as `rglob` would) dominates scan time on repos with
    materialized build caches.
    """
    stack = [repo]
    while stack:
        d = stack.pop()
        for entry in _iterdir_or_empty(d):
            name = entry.name
            if entry.is_dir():
                if name in PRUNE_DIRS or name.startswith("target"):
                    continue
                stack.append(entry)
            elif name == "Cargo.toml":
                yield entry


MAX_SCAN_WORKERS = 4

_scan_local = threading.local()


def _file_text_cache() -> dict[Path, str | None]:
    """Return the current scan worker's source-text cache."""
    cache = getattr(_scan_local, "file_text", None)
    if cache is None:
        cache = {}
        _scan_local.file_text = cache
    return cache


def _resolved_cache() -> dict[Path, Path]:
    """Return the current scan worker's path-resolution cache."""
    cache = getattr(_scan_local, "resolved", None)
    if cache is None:
        cache = {}
        _scan_local.resolved = cache
    return cache


def _lexical_path(path: Path) -> Path:
    """Return an absolute normalized path without querying the filesystem."""
    return Path(os.path.abspath(os.fspath(path)))


def _snapshot_paths() -> dict[Path, Path] | None:
    """Return the current immutable snapshot's lexical-to-canonical map."""
    return getattr(_scan_local, "snapshot_paths", None)


def _snapshot_file_exists(path: Path) -> bool:
    """Return whether `path` is a file in the current immutable snapshot."""
    files = getattr(_scan_local, "snapshot_files", None)
    return path.is_file() if files is None else _lexical_path(path) in files


def _snapshot_child_mods(parent: Path):
    """Return immediate child `mod.rs` files without a snapshot glob."""
    children = getattr(_scan_local, "snapshot_child_mods", None)
    if children is None:
        return parent.glob("*/mod.rs")
    return children.get(_lexical_path(parent), ())


def _resolved(path: Path) -> Path:
    """`path.resolve()`, once per scan worker.

    `Path.resolve` is a filesystem round trip, and one scan resolves the same
    paths thousands of times: `rust_files` resolves every directory entry to
    test it against the ignore set, `_cached_text` resolves to key the text
    cache, the module walk resolves to key its visited set, and
    `declared_cfg_test` resolves each entry and its parents. Profiling one
    member scan measured 13,215 resolutions for 4,281 distinct paths, 3.4 s
    of a 28 s scan, none of which can differ within a scan because the tree is
    not mutated while it is read.
    """
    snapshot_paths = _snapshot_paths()
    if snapshot_paths is not None:
        lexical = _lexical_path(path)
        return snapshot_paths.get(lexical, lexical)
    cache = _resolved_cache()
    got = cache.get(path)
    if got is None:
        got = path.resolve()
        cache[path] = got
    return got


def _stripped_text_cache() -> dict[str, str]:
    """Return the current scan worker's comment-stripped source cache."""
    cache = getattr(_scan_local, "stripped", None)
    if cache is None:
        cache = {}
        _scan_local.stripped = cache
    return cache


def _stripped(text: str | None) -> str | None:
    """`text` with its comments blanked, once per distinct text per worker.

    Two readers want the stripped form: the module-graph walk, so a
    commented-out `mod` is not an edge, and the production-code class pass, so
    a doc comment arguing about a token is not a use of it. Over a scan they
    present the same text for every production file that declares no
    test-gated item, because that file's production region is the whole file.
    Profiling one member scan measured 3,459 strips for 1,989 distinct texts.

    Keyed on the text rather than the path, because the two callers do not
    always hold the same slice: `split_test_region` joins a fresh production
    string, so a path key would miss on every test-adjacent file. A value key
    is exactly as correct -- the transform is a pure function of its input --
    and Python caches a string's hash, so a repeat lookup is a dict hit. One
    stripped copy per distinct text is the same order of memory
    `_file_text_cache` already holds in unstripped form.
    """
    if text is None:
        return None
    cache = _stripped_text_cache()
    got = cache.get(text)
    if got is None:
        got = strip_comments(text)
        cache[text] = got
    return got


def _cfg_test_decl_cache() -> dict[Path, tuple[frozenset[str], frozenset[Path]]]:
    """Return the current scan worker's cfg-test declaration cache."""
    cache = getattr(_scan_local, "cfg_test_decls", None)
    if cache is None:
        cache = {}
        _scan_local.cfg_test_decls = cache
    return cache


def _clear_scan_caches() -> None:
    """Drop per-scan read caches so repeated scans see fresh content.

    The resolution cache is cleared for correctness, not only to release
    memory: a `Path.resolve` result is true only for the tree it was taken
    from, so a rescan after a checkout moved a path must ask again. The
    stripped cache is keyed on the text itself, so a changed file is a changed
    key and cannot be served stale; it is dropped so its memory goes with the
    rest.
    """
    _file_text_cache().clear()
    _cfg_test_decl_cache().clear()
    _resolved_cache().clear()
    _stripped_text_cache().clear()
    _scan_local.snapshot_paths = None
    _scan_local.snapshot_files = None
    _scan_local.snapshot_child_mods = None


def _cfg_test_decls(cand: Path) -> tuple[frozenset[str], frozenset[Path]]:
    """Stems and redirected files a candidate declares under `#[cfg(test)]`.

    One regex pass over each parent file serves both matchers
    (`src/foo/tests.rs` vs `src/foo/mod.rs` is O(n) per directory, not
    O(n^2)). A declaration may redirect its file with `#[path]`, resolved
    against the declaring file's directory like `_child_candidates`, so a
    sidecar can live outside the declarer's own directory — moirai-iter
    gates `#[path = "../async_iter_tests.rs"] mod async_iter_tests;` from
    `src/async_iter/mod.rs`.
    """
    cache = _cfg_test_decl_cache()
    cached = cache.get(cand)
    if cached is None:
        text = _cached_text(cand)
        if text:
            stems: set[str] = set()
            paths: set[Path] = set()
            for match in CFG_TEST_MOD_ALL.finditer(text):
                stems.add(match.group("stem"))
                attr = PATH_ATTR.search(match.group("attrs").rstrip())
                if attr:
                    paths.add(_resolved(cand.parent / attr.group(1)))
            cached = (frozenset(stems), frozenset(paths))
        else:
            cached = (frozenset(), frozenset())
        cache[cand] = cached
    return cached


def _cfg_test_sidecars(cand: Path) -> frozenset[str]:
    """Module stems a candidate parent declares under `#[cfg(test)]`."""
    return _cfg_test_decls(cand)[0]


def _cached_text(path: Path) -> str | None:
    """Read a file at most once per scan; `None` when unreadable.

    `scan_repo` touches the same sources in up to three passes (the class
    scan, `declared_cfg_test`'s parent lookups, and the module-graph walk),
    so a shared canonical-path cache turns cold scans' repeated disk I/O and
    transient allocations into one read per file.
    """
    snapshot_paths = _snapshot_paths()
    lexical = _lexical_path(path)
    if snapshot_paths is not None and lexical not in snapshot_paths:
        return None
    key = _resolved(path)
    cache = _file_text_cache()
    if key not in cache:
        try:
            cache[key] = key.read_text(encoding="utf-8", errors="replace")
        except OSError:
            cache[key] = None
    return cache[key]


def _snapshot_source_census(
    repo: Path,
    member: str | None = None,
) -> tuple[list[Path], list[Path], list[Path]]:
    """Inventory an immutable snapshot and cache every Rust source once.

    A materialized revision cannot change during its scan and contains only
    tracked files. One traversal can therefore supply both source and manifest
    inventories, seed canonical paths without a filesystem resolution per
    entry, and read each canonical Rust source once. The detector inventory
    retains its cache/output pruning. A separate orphan inventory descends
    every directory below `src/`, matching `src.rglob("*.rs")` exactly even
    for a valid module whose directory begins with `target`. Symlinks retain
    `Path.resolve` semantics at their boundary; ordinary descendants derive
    their canonical path from the already-canonical parent.
    """
    root = _lexical_path(repo)
    root_canonical = repo.resolve()
    paths: dict[Path, Path] = {root: root_canonical}
    manifests: list[Path] = []
    sources: list[Path] = []
    orphan_sources: list[Path] = []
    canonical_sources: dict[Path, Path] = {}
    files: set[Path] = set()
    # The seed is the scanned root's own name, and a snapshot's directory
    # carries a disambiguator when one checkout is materialized twice into
    # one scratch, so the member's name decides it whenever it is known.
    root_name = member if member is not None else repo.name
    stack: list[tuple[Path, Path, bool, bool]] = [
        (repo, root_canonical, True, root_name == "src")
    ]
    text_cache = _file_text_cache()
    ignored = git_ignored_paths(repo)

    while stack:
        directory, canonical_directory, detector_visible, under_src = stack.pop()
        for entry in _iterdir_or_empty(directory):
            lexical = _lexical_path(entry)
            canonical = (
                entry.resolve()
                if entry.is_symlink()
                else canonical_directory / entry.name
            )
            paths[lexical] = canonical
            paths[_lexical_path(canonical_directory / entry.name)] = canonical
            paths[_lexical_path(canonical)] = canonical
            name = entry.name
            if canonical in ignored:
                continue
            if entry.is_dir():
                child_under_src = under_src or name == "src"
                child_visible = detector_visible and not (
                    name in PRUNE_DIRS or name.startswith("target")
                )
                if not child_visible and not child_under_src:
                    continue
                stack.append(
                    (entry, canonical, child_visible, child_under_src)
                )
            else:
                if entry.is_file():
                    files.update(
                        (lexical, _lexical_path(canonical_directory / name))
                    )
                    files.add(_lexical_path(canonical))
                if detector_visible and name == "Cargo.toml":
                    manifests.append(entry)
                elif name.endswith(".rs"):
                    if detector_visible:
                        sources.append(entry)
                    if under_src:
                        orphan_sources.append(entry)
                    if detector_visible or under_src:
                        canonical_sources.setdefault(canonical, entry)

    child_mods: dict[Path, list[Path]] = {}
    for source in canonical_sources.values():
        if source.name != "mod.rs":
            continue
        parent = source.parent.parent
        canonical_parent = paths.get(_lexical_path(parent), _lexical_path(parent))
        for key in {_lexical_path(parent), _lexical_path(canonical_parent)}:
            child_mods.setdefault(key, []).append(source)

    def read_source(item: tuple[Path, Path]) -> tuple[Path, str | None]:
        canonical, source = item
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = None
        return canonical, text

    with ThreadPoolExecutor(max_workers=MAX_SCAN_WORKERS) as pool:
        for canonical, text in pool.map(read_source, canonical_sources.items()):
            text_cache[canonical] = text

    _scan_local.snapshot_paths = paths
    _scan_local.snapshot_files = files
    _scan_local.snapshot_child_mods = child_mods
    return manifests, sources, orphan_sources


def _literal_end(text: str, start: int) -> int:
    """Index just past the string or char literal opening at `start`.

    `text[start]` is `"` or `'`. A `'` is only a char literal when a closing
    quote follows the one-character body; otherwise it is a lifetime
    (`'static`, `'a`), which has no terminator to scan for. Escapes are
    consumed as a unit so `'\\''` and `"a\\"b"` close where they mean to.
    """
    quote = text[start]
    i = start + 1
    n = len(text)
    if quote == "'":
        if i < n and text[i] == "\\":
            return min(n, i + 2)
        return min(n, i + 1) if i < n and text[i + 1 : i + 2] == "'" else start
    while i < n:
        if text[i] == "\\":
            i += 2
        elif text[i] == '"':
            return i + 1
        else:
            i += 1
    return n


def _raw_string_end(text: str, start: int) -> int | None:
    """Index just past the raw string beginning at `start`, or `None`.

    `start` is the `r` of an `r".."` / `r#".."#` literal, optionally `b`- or
    `br`-prefixed, with the opening quote or first `#` immediately after it.
    A raw string's contents are never a comment: an `r"https://host"` operand
    contains `//` that a naive strip would read as a line comment.
    """
    n = len(text)
    j = start + 1
    while j < n and text[j] in "r#":
        j += 1
    if j >= n or text[j] != '"':
        return None
    hashes = j - start - 1
    terminator = '"' + "#" * hashes
    end = text.find(terminator, j + 1)
    return n if end < 0 else end + len(terminator)


# The only characters `strip_comments` acts on: `/` (both comment openers),
# `r` and `b` (the raw-string prefixes it tests), and the two quotes. A scan
# that stepped one character at a time spent 24.5 million `startswith` calls on
# 2.6 MB of source; searching for the next of these reaches the same positions
# in one C-level pass per construct instead of per character.
_STRIP_NEXT = re.compile(r"[/rb\"']")
# Inside a block comment only these two change the nesting depth, so the body
# between them needs no per-character reading either.
_BLOCK_DELIM = re.compile(r"/\*|\*/")


def strip_comments(text: str, *, mask_literals: bool = False) -> str:
    """Blank every Rust comment in `text`, keeping every offset and newline.

    Set `mask_literals` to replace literal contents with opaque tokens when
    scanning for Rust items. Each occupied line remains occupied.

    Two properties are load-bearing and both are why this is not a regex
    substitution or a line filter.

    *Offsets survive.* `_walk_mods` indexes back into the matched text for the
    `#[path = ..]` attribute belonging to a declaration, so a strip that
    shortened the string would slide the attribute out from under it.
    Blanking in place (newlines kept, so line numbers hold too) leaves every
    index valid and every match position a real code position.

    *Literals survive.* `"https://host"` and `r#"a // b"#` contain `//` that a
    naive scan reads as a line comment, and blanking from there to the newline
    erases real code on the same line. That failure is silent and in the
    dangerous direction: these counts are a ratchet, and a ratchet that
    undercounts is a floor that no longer holds. String and char literals, raw
    string hashes, and `'a` lifetimes are therefore scanned past rather than
    blanked.

    This is what makes a commented-out declaration stop being one. `MOD_DECL`
    has no line-start anchor, so `// pub mod poiseuille_bifurcation;` read as
    a live module edge: the walk believed it had reached the file, and
    `orphan_modules` — whose entire job is surfacing files rustc never
    compiled — reported zero for a 386-line file that no build ever built.
    The mirror image was worse: deleting that comment as a
    `commented_out_code` cleanup *raised* the class, so the ratchet penalised
    the correct action (audit §3.4).

    It is equally what makes prose about a code token stop counting as the
    token. A doc comment arguing *against* `SeqCst` ("lost under any ordering
    (SeqCst included)") is reasoning, not a use of it, and counting it meant
    the class could not reach zero without deleting the happens-before
    rationale — 45 of moirai's 80 recorded sites were comment text (audit
    §3.3).
    """
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        # Jump to the next position that can start something, rather than
        # testing every character. The positions the old per-character form
        # acted on are exactly the ones holding `/` (both comment openers
        # start with it), `r` or `b` (the raw-string prefixes it tests), or a
        # quote; those three sets are disjoint, so the dispatch below reaches
        # the same branch for every input. Ordinary code between them needs no
        # inspection at all: it is copied to `out` unchanged and can never be
        # mistaken for a comment, because a comment opener needs one of these
        # characters.
        match = _STRIP_NEXT.search(text, i)
        if match is None:
            break
        i = match.start()
        char = text[i]
        fill = " "
        if char == "/":
            if text.startswith("//", i):
                end = text.find("\n", i)
                end = n if end < 0 else end
            elif text.startswith("/*", i):
                depth, end = 1, i + 2
                while end < n and depth:
                    # Nesting needs a `depth` counter, but the search for the
                    # next delimiter can still skip a whole comment body: only
                    # `/*` and `*/` change the count, so no other character in
                    # between needs reading.
                    inner = _BLOCK_DELIM.search(text, end)
                    if inner is None:
                        end, depth = n, 0
                        break
                    end = inner.start()
                    if text.startswith("/*", end):
                        depth = depth + 1
                        end += 2
                    else:
                        depth = depth - 1
                        end += 2
            else:
                i += 1
                continue
        elif char == "r" or char == "b":
            if (raw_end := _raw_string_end(text, i)) is None:
                i += 1
                continue
            if not mask_literals:
                i = raw_end
                continue
            end, fill = raw_end, "@"
        else:
            lit_end = _literal_end(text, i)
            if lit_end <= i or not mask_literals:
                i = max(i + 1, lit_end)
                continue
            end, fill = lit_end, "@"
        for k in range(i, min(end, n)):
            if out[k] != "\n":
                out[k] = fill
        i = end
    return "".join(out)


def _manifest_use(match: re.Match[str]) -> str:
    """Remove one complete use tree, leaving malformed text available to the audit."""
    depth = 0
    state = "tree"
    for token_match in USE_TREE_TOKEN.finditer(match["tree"]):
        token = token_match[0]
        identifier = token.isidentifier() or token.startswith("r#") or token == "$crate"
        if state == "tree" and token == "::":
            state = "segment"
        elif state in ("tree", "segment") and token == "{":
            depth += 1
            state = "tree"
        elif state in ("tree", "segment") and token == "*":
            state = "end"
        elif state in ("tree", "segment") and identifier:
            state = "path"
        elif state == "path" and token == "::":
            state = "segment"
        elif state == "path" and token == "as":
            state = "alias"
        elif state == "alias" and identifier:
            state = "end"
        elif depth and state in ("path", "end") and token == ",":
            state = "tree"
        elif depth and state in ("tree", "path", "end") and token == "}":
            depth -= 1
            state = "end"
        else:
            return match[0]
    if depth or state not in ("path", "end"):
        return match[0]
    return "\n" * match[0].count("\n")


def manifest_body_lines(text: str) -> int:
    """Count implementation lines independently of how Rust use trees wrap."""
    source = strip_comments(text, mask_literals=True)
    body = MANIFEST_USE.sub(_manifest_use, source)
    return sum(not MANIFEST_PASSTHROUGH.match(line) for line in body.splitlines())


def _walk_mods(root: Path, seen: set[Path]) -> None:
    """Depth-first close the module and include graphs from one crate root.

    The graph is read from `strip_comments` output, so a declaration that was
    commented out is not an edge. Reaching fewer files can only *raise*
    `orphan_modules` — which is the point: a file no edge names is a file
    rustc, clippy and the test runner never built.
    """
    root = _resolved(root)
    if root in seen or not _snapshot_file_exists(root):
        return
    seen.add(root)
    code = _stripped(_cached_text(root))
    if code is None:
        return
    for m in MOD_DECL.finditer(code):
        attr = PATH_ATTR.search(code[:m.start()].rstrip())
        for cand in _child_candidates(root, m.group(1), attr.group(1) if attr else None):
            if _snapshot_file_exists(cand):
                _walk_mods(cand, seen)
                break
    crate_root = next(
        (parent for parent in (root.parent, *root.parents)
         if _snapshot_file_exists(parent / "Cargo.toml")),
        root.parent,
    )
    for match in INCLUDE_PATH.finditer(code):
        relative = match.group("relative")
        included = match.group("concat") or relative
        owner = crate_root if match.group("concat") else root.parent
        candidate = owner / included.lstrip("/\\")
        if _snapshot_file_exists(candidate):
            _walk_mods(candidate, seen)


def count_nonzero_nextest_retries(text: str) -> int:
    """Profiles in a nextest config whose `retries` is not zero.

    A retry reruns a test that already failed and reports whichever attempt
    finished last, so an intermittent failure passes the gate with its cause
    never found, and a real failure pays a full extra test latency per
    occurrence. The rule is zero in every profile, so any nonzero value is a
    violation wherever it appears.

    Parsed as TOML rather than grepped, so an `overrides` block or a comment
    that merely mentions the key cannot be miscounted as a profile setting.
    """
    if not text:
        return 0
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return 0
    profiles = data.get("profile")
    if not isinstance(profiles, dict):
        return 0
    offenders = 0
    for body in profiles.values():
        if isinstance(body, dict) and body.get("retries", 0) != 0:
            offenders += 1
    return offenders


def count_orphan_modules(
    repo: Path,
    manifests: list[Path] | None = None,
    source_paths: list[Path] | None = None,
) -> int:
    """`.rs` files under a crate `src/` that no source edge reaches.

    Cargo compiles only what the module or include graph names, so an undeclared
    file is
    invisible to rustc, clippy, and the test runner while every text-based
    scan (including this one's other classes) still counts it — dead weight
    that inflates debt figures and silently rots. Crate roots are the targets
    Cargo builds: `src/lib.rs`, `src/main.rs`, `src/bin/*.rs`, and
    `src/bin/<name>/main.rs`.

    `manifests` and `source_paths` are the per-repository inventory collected
    by [scan_repo]. Reusing them avoids another directory traversal when the
    caller already holds the immutable snapshot census.
    """
    sources: set[Path] = set()
    roots: list[Path] = []
    if manifests is None:
        manifests = list(cargo_manifests(repo))
    for manifest in manifests:
        src = manifest.parent / "src"
        if not src.is_dir():
            continue
        if source_paths is None:
            sources.update(_resolved(p) for p in src.rglob("*.rs"))
        else:
            sources.update(
                _resolved(path)
                for path in source_paths
                if path.is_relative_to(src)
            )
        roots.extend(src / stem for stem in ("lib.rs", "main.rs")
                     if (src / stem).is_file())
        bins = src / "bin"
        if bins.is_dir():
            roots.extend(bins.glob("*.rs"))
            roots.extend(d / "main.rs" for d in bins.iterdir()
                         if (d / "main.rs").is_file())
    seen: set[Path] = set()
    for r in roots:
        _walk_mods(r, seen)
    return len(sources - seen)


# Module trees are shallow; the bound only stops a cycle from a `#[path]`
# attribute pointing a module at its own directory.
_MAX_MODULE_DEPTH = 16


def declared_cfg_test(entry: Path, _depth: int = 0) -> bool:
    """True when this file is declared under `#[cfg(test)]`, directly or above.

    The co-located sidecar convention (`src/foo/tests.rs` declared by
    `src/foo/mod.rs` as `#[cfg(test)] mod tests;`) puts the gate in the
    *parent*, so neither a path-part match nor an in-file `#[cfg(test)]`
    sees it. A `#[path]` attribute can place the sidecar anywhere relative
    to its declarer, so sibling-directory `mod.rs` files are consulted too:
    moirai-iter gates `../async_iter_tests.rs` from `src/async_iter/mod.rs`,
    which no parent-of-entry lookup reaches. Without these checks such
    files scan as production code.

    A directory module's own gate sits one level up: `src/foo/mod.rs` named
    by `mod foo;` declares through its *file stem*, but when the directory
    is declared as `#[cfg(test)] mod codelet;` the file is
    `src/foo/codelet/mod.rs`, whose entry stem (`mod`) matches nothing —
    apollo's test-only `codelet` counted as production code (the 4th
    `lane_kernel_uninlined` site). When the entry is a `mod.rs`, the parent
    directory's name is the module stem, so the grandparent's declarers are
    consulted with it.
    """
    parent = entry.parent
    resolved = _resolved(entry)
    stems_to_check = [entry.stem]
    if entry.name in ("mod.rs", "lib.rs"):
        stems_to_check.append(parent.name)
    candidates = [parent / "mod.rs", parent / "lib.rs", parent / "main.rs",
                  parent.with_suffix(".rs")]
    candidates.extend(_snapshot_child_mods(parent))
    if entry.name in ("mod.rs", "lib.rs"):
        grandparent = parent.parent
        candidates.extend([grandparent / "mod.rs", grandparent / "lib.rs",
                           grandparent / "main.rs", grandparent / f"{parent.name}.rs"])
        candidates.extend(_snapshot_child_mods(grandparent))
    for cand in candidates:
        if cand == entry:
            continue
        stems, paths = _cfg_test_decls(cand)
        if any(stem in stems for stem in stems_to_check) or resolved in paths:
            return True
    # A gate is inherited: `#[cfg(test)] mod probe;` makes every module under
    # `probe/` test code too, and only `probe/mod.rs` carries the declaration
    # the loop above can see. Splitting one gated file into a directory of
    # modules therefore reclassified all of them as production — apollo's
    # pinned probe turned 25 measurement `println!`s into print debt without a
    # line of it changing. Ask the declaring file the same question.
    if entry.name != "mod.rs" and _depth < _MAX_MODULE_DEPTH:
        owner = parent / "mod.rs"
        if _snapshot_file_exists(owner) and owner != entry:
            return declared_cfg_test(owner, _depth + 1)
    return False


def git_output(*args: str, cwd: Path = ROOT) -> str:
    """Run a read-only Git query and return its output or a useful error."""
    try:
        result = execute_git(cwd, args, timeout=GIT_TIMEOUT_SECONDS)
    except GitProcessError as exc:
        raise RuntimeError(str(exc)) from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or "git command failed")
    return result.stdout.decode("utf-8", errors="replace")


def require_materialized_providers(
    stack_root: Path,
    members: set[str],
) -> list[Path]:
    """Return registered provider roots after proving each is materialized.

    A linked Atlas worktree contains the registered ``repos/<name>``
    directories even when their submodules were never initialized. Scanning
    those empty directories reports false zeroes and can make an incomplete
    scan appear faster. A real submodule or standalone checkout always owns a
    ``.git`` file or directory at its root, which is the exact distinction the
    scan needs before traversing source.
    """
    member_root = stack_root / "repos"
    providers = [member_root / name for name in sorted(members)]
    missing = [provider.name for provider in providers if not (provider / ".git").exists()]
    if missing:
        names = ", ".join(missing)
        raise RuntimeError(
            f"provider checkouts are not materialized: {names}; initialize submodules"
        )
    return providers


def gitlink_revision(root_revision: str, path: str, root: Path = ROOT) -> str:
    """Return the gitlink commit recorded at *path* in a root revision."""
    fields = git_output("ls-tree", root_revision, "--", path, cwd=root).strip().split(maxsplit=3)
    if len(fields) != 4 or fields[0] != "160000" or fields[1] != "commit":
        raise RuntimeError(f"{root_revision}:{path} is not a gitlink")
    return fields[2]


def git_ignored_paths(repo: Path) -> frozenset[Path]:
    """Absolute paths this checkout's git ignores, collapsed at the directory.

    A live scan walks the filesystem, so anything a member's `.gitignore`
    covers is scanned as if it were the repository's own source. It is not:
    it is this machine's, a CI checkout has none of it, and no commit can
    change what it counts -- the same argument the scan already makes for
    `target_forks` and `root_sprawl_untracked`. apollo's ignored
    `/artifacts/` held four identical copies of a probe script, and their
    eight `println!` calls were reported as library print debt on a
    repository whose committed tree contains none.

    `--directory` collapses a wholly ignored directory into one entry, so
    the walk below prunes at the top rather than testing every file. An
    archived snapshot of a recorded revision has no `.git` and contains only
    tracked content, so the empty set is the right answer there.
    """
    if _is_unmaterialized_checkout(repo) or not (repo / ".git").exists():
        return frozenset()
    try:
        result = execute_git(
            repo,
            (
                "ls-files",
                "--others",
                "--ignored",
                "--exclude-standard",
                "--directory",
                "-z",
            ),
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except GitProcessError as exc:
        raise RuntimeError(f"cannot list ignored paths in {repo}") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or f"cannot list ignored paths in {repo}")
    paths = set()
    for raw_entry in result.stdout.split(b"\0"):
        entry = os.fsdecode(raw_entry).removesuffix("/")
        if entry:
            paths.add((repo / entry).resolve())
    return frozenset(paths)


def is_under_ignored_path(path: Path, ignored: frozenset[Path]) -> bool:
    """Return whether `path` or one of its ancestors is ignored."""
    resolved = _resolved(path)
    return resolved in ignored or any(parent in ignored for parent in resolved.parents)


def rust_files(repo: Path):
    """Yield (path, is_testish) for every .rs file, pruning caches and lanes."""
    ignored = git_ignored_paths(repo)
    stack = [repo]
    while stack:
        d = stack.pop()
        for entry in _iterdir_or_empty(d):
            name = entry.name
            if _resolved(entry) in ignored:
                continue
            if entry.is_dir():
                if name in PRUNE_DIRS or name.startswith("target"):
                    continue
                stack.append(entry)
            elif name.endswith(".rs"):
                # Match directory parts only: `entry.parts` includes the file
                # name, so a file literally named `tests.rs` never matched the
                # `tests` part and was scanned as production.
                testish = any(
                    _is_testish_path_part(p) for p in entry.parent.parts
                ) or declared_cfg_test(entry)
                yield entry, testish


# What identifies a member's lockfile checker by content. Counting the path
# `scripts/lockfile.py` let a moved or renamed copy fall out of the ratchet
# without being deleted, which is the behaviour
# ATLAS-LOCKFILE-COPY-COUNT-CONTENT pins.
#
# Two signatures because the copies are not one vintage: the current checker
# carries the staged entry point, while iris's older copy only has the
# check/regenerate pair. A file counts when either signature is complete; the
# baseline's 28 recorded copies remain 28 (27 with both, iris with the pair).
LOCKFILE_CHECKER_SIGNATURES = (
    ("--check-staged", "def check_staged"),
    ("def check()", "def regenerate()", "Cargo.lock"),
)


def python_files(repo: Path):
    """Yield every `.py` file, pruning caches, lanes and ignored paths.

    The Python counterpart of [`rust_files`], for a content test that must
    follow a file wherever a member moves or renames it. A materialized
    snapshot contains only tracked files and has no ignore list; a live
    checkout supplies one, so local build state cannot count as a copy.
    """
    ignored = git_ignored_paths(repo)
    stack = [repo]
    while stack:
        directory = stack.pop()
        for entry in _iterdir_or_empty(directory):
            name = entry.name
            if _resolved(entry) in ignored:
                continue
            if entry.is_dir():
                if name in PRUNE_DIRS or name.startswith("target"):
                    continue
                stack.append(entry)
            elif name.endswith(".py"):
                yield entry


def count_member_lockfile_copies(repo: Path) -> int:
    """Whether the member carries a lockfile checker, wherever it sits.

    Identity is content, not path: either the staged entry point plus its
    implementation, or the older check/regenerate pair. A file that only
    quotes the flag or mentions `Cargo.lock` does not count.
    """
    for path in python_files(repo):
        text = _cached_text(path)
        if text is None:
            continue
        if any(
            all(marker in text for marker in group)
            for group in LOCKFILE_CHECKER_SIGNATURES
        ):
            return 1
    return 0


def executable_source_dirs(
    repo: Path,
    manifests: list[Path] | None = None,
) -> set[Path]:
    """Return source roots whose package entry point is a binary.

    Binary support modules are executable surfaces even when their own file
    is not named `main.rs`; counting their stdout/stderr as library output
    produces false positives for task runners such as `xtask`.

    `manifests` reuses the inventory collected by [scan_repo] when available;
    the optional argument preserves the direct helper contract used by tests.
    """
    roots: set[Path] = set()
    if manifests is None:
        manifests = list(cargo_manifests(repo))
    for manifest in manifests:
        source = manifest.parent / "src"
        if (source / "main.rs").is_file():
            roots.add(source)
    return roots


CFG_ATTR_OPEN = re.compile(r"#!?\[\s*cfg\s*\(")
CFG_PREDICATE_TOKEN = re.compile(r"[A-Za-z_]\w*|\(|\)")


def cfg_predicate_is_test_gated(predicate: str) -> bool:
    """True when the predicate can only hold under `test`.

    Structural, not textual: `test` requires test; `all(..)` requires it when
    any conjunct does; `any(..)` only when every branch does — an item under
    `any(test, feature = "std")` is production whenever the feature is on
    (consus gates 370 production `unwrap()`s that way); `not(..)` never
    requires it. String values are blanked so `feature = "test-utils"` names
    no predicate.
    """
    tokens = CFG_PREDICATE_TOKEN.findall(re.sub(r'"[^"]*"', '""', predicate))
    position = 0

    def parse() -> bool:
        nonlocal position
        if position >= len(tokens):
            return False
        token = tokens[position]
        position += 1
        if token in ("(", ")"):
            return False
        if position < len(tokens) and tokens[position] == "(":
            position += 1
            branches = []
            while position < len(tokens) and tokens[position] != ")":
                branches.append(parse())
            position += 1  # the closing parenthesis
            if token == "all":
                return any(branches)
            if token == "any":
                return bool(branches) and all(branches)
            return False  # `not(..)` and unknown operators
        return token == "test"

    return parse()


def _paren_end(text: str, open_index: int) -> int:
    """Index just past the `)` matching the `(` at `open_index`."""
    depth = 0
    for i in range(open_index, len(text)):
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _item_end(text: str, start: int) -> int:
    """Index just past the item that begins after its attributes at `start`.

    Skips further attributes and comments, then ends the item at the first
    top-level `{` block (through its matching brace) or `;`; bracket depth
    keeps a `;` inside `[u8; 3]` or a `{` inside `Lazy::new(|| { .. })`
    from ending it early.
    """
    i, n = start, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
        elif text.startswith("#[", i) or text.startswith("#![", i):
            close = text.find("]", i)
            i = n if close < 0 else close + 1
        elif text.startswith("//", i):
            newline = text.find("\n", i)
            i = n if newline < 0 else newline + 1
        else:
            break
    depth = 0
    while i < n:
        c = text[i]
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "{" and depth == 0:
            return _brace_end(text, i)
        elif c == ";" and depth == 0:
            return i + 1
        i += 1
    return n


def split_test_region(text: str) -> tuple[str, str]:
    """Split a source file into its production and test-gated text.

    Every item under a `#[cfg(..)]` whose predicate names `test` outside a
    `not(...)` is test text — `#[cfg(test)] mod tests { .. }`, a
    `#[cfg(all(test, windows))] macro_rules!`, a `#[cfg(test)] mod tests;`
    sidecar declaration — scoped to that item, so production code that
    follows a test item stays production. The earlier form cut the file at
    the first literal `#[cfg(test)]`, which missed compound predicates (two
    apollo timing macros counted as library `eprintln!`) and swept everything
    after the cut into the test side.
    """
    production: list[str] = []
    tests: list[str] = []
    cursor = 0
    for match in CFG_ATTR_OPEN.finditer(text):
        if match.start() < cursor:
            continue
        close = _paren_end(text, match.end() - 1)
        attribute_end = text.find("]", close)
        if attribute_end < 0:
            break
        if not cfg_predicate_is_test_gated(text[match.end():close - 1]):
            continue
        # An inner attribute (`#![cfg(test)]`) is file-scoped: rustc compiles
        # the whole file only under that predicate, so the whole file is test
        # text. `_item_end` would instead stop at the first top-level `;`, and
        # the regex previously could not match `#![` at all -- so a
        # whole-file test module was counted as production in full. gaia's
        # `csg/boolean/indexed_tests.rs` is 1041 lines carrying 34 `.unwrap()`
        # that never run outside the test configuration, and its recorded
        # `unwrap_production` floor sat 34 above the truth (audit §3.2).
        if text.startswith("#!", match.start()):
            production.append(text[cursor:match.start()])
            tests.append(text[match.start():])
            return "".join(production), "".join(tests)
        item_end = _item_end(text, attribute_end + 1)
        production.append(text[cursor:match.start()])
        tests.append(text[match.start():item_end])
        cursor = item_end
    production.append(text[cursor:])
    return "".join(production), "".join(tests)


LANE_KERNEL_IMPL = re.compile(r"impl(?:<[^>]*>)?\s+LaneKernel\s*<")
LANE_KERNEL_CALL = re.compile(r"\bfn\s+call\s*<")
INLINE_ALWAYS = re.compile(r"#\[\s*inline\s*\(\s*always\s*\)\s*\]")
# A `LaneKernel::call` body above this many lines must be
# `#[inline(always)]` (hermes HS-VECTORIZE-LARGE-KERNEL-2026-08-28). The
# `#[runtime_dispatch]` expansion's `#[target_feature]` helper is the only
# feature-carrying frame; a large body makes LLVM decline to inline it, and
# the body then codegens at the baseline ISA — zero FMA, per-operation
# feature detection, ~30x. Small bodies inline anyway, so they are exempt.
LANE_KERNEL_INLINE_THRESHOLD = 100


def _brace_end(text: str, open_index: int) -> int:
    """Index just past the `}` matching the `{` at `open_index`."""
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def count_lane_kernel_uninlined(text: str) -> int:
    """Count `LaneKernel::call` bodies above the threshold without the inline attr.

    A large `#[target_feature]` kernel body that is not `#[inline(always)]`
    silently compiles at the baseline ISA — the exact ~30x defect hermes
    `HS-VECTORIZE-LARGE-KERNEL-2026-08-28` documents. This closes the
    consumer half: hermes owns the kernel entry, but a consumer's large
    `call` body must still be inlined into the feature-carrying wrapper. The
    detector is a line-count heuristic, deliberately mirroring the manual
    brace-match census the backlog records; `#[inline(always)]` is searched
    in the text immediately preceding the `fn call` within the same impl.
    """
    # A plain-substring pre-filter: both regexes require the literal
    # `LaneKernel`, which ~0.3% of the fleet's files contain. Running the two
    # patterns over every file costs ~1s per fleet scan; the pre-filter answers
    # in ~0.04s with identical counts.
    if "LaneKernel" not in text:
        return 0
    count = 0
    for impl in LANE_KERNEL_IMPL.finditer(text):
        brace = text.find("{", impl.end())
        if brace == -1:
            continue
        end = _brace_end(text, brace)
        impl_body = text[brace:end]
        for call in LANE_KERNEL_CALL.finditer(impl_body):
            call_brace = impl_body.find("{", call.start())
            if call_brace == -1:
                continue
            body = impl_body[call_brace:_brace_end(impl_body, call_brace)]
            lines = body.count("\n") + 1
            if lines < LANE_KERNEL_INLINE_THRESHOLD:
                continue
            preceding = impl_body[max(0, call.start() - 250):call.start()]
            if not INLINE_ALWAYS.search(preceding):
                count += 1
    return count


# Third-party crates that duplicate a capability the stack owns first-party
# (ADR 0055 substrate contract). Each has a first-party provider: `nalgebra`
# and `ndarray` against `leto`, `rayon` against `moirai`, `num-traits` against
# `eunomia`.
#
# Runtime dependencies only. These crates stay legitimate as *comparison
# baselines*: `moirai-parallel` benchmarks itself against `rayon`, which is the
# interop-or-comparison-target role the first-party supremacy rule sanctions.
# Forbidding the baseline would forbid measuring the provider against the thing
# it replaces, so dev-dependencies, build-dependencies, benches, and examples
# are all outside the check.
#
# `[workspace.dependencies]` is likewise outside it: that table declares a
# version for members to opt into, and declaring one activates nothing. A crate
# enters the graph only through its own `[dependencies]`.
PROHIBITED_SUBSTRATE = frozenset({"nalgebra", "ndarray", "rayon", "num-traits"})


def is_measurement_harness(parsed: dict) -> bool:
    """Is this manifest a benchmark harness rather than shipped code?

    A crate that is unpublished and declares bench targets exists to measure,
    and a measurement harness legitimately depends on the baseline it measures
    against: `moirai-benchmarks` is unpublished, declares only `[[bench]]`
    targets named `*_comparison`, and is consumed by nothing. Its `rayon`
    dependency is the thing Moirai is compared to, which is exactly the role
    the first-party supremacy rule sanctions.

    Such a crate lists that baseline under `[dependencies]` rather than
    `[dev-dependencies]`, because a harness crate's own targets are its
    runtime. Section alone therefore cannot separate a harness baseline from a
    shipped dependency; the crate's purpose can.
    """
    if parsed.get("package", {}).get("publish", True) is not False:
        return False
    return bool(parsed.get("bench"))


def member_package_name(manifest_text: str) -> str | None:
    """Return the `[package] name` declared by a manifest, or `None` when absent.

    Used to label the architecture-test consumer. Workspace-member crates
    carry their name in `[package].name`; a workspace root (no `[package]`
    table) returns `None` so the architecture-test skips it — a workspace
    root has no published `[dependencies]` of its own, so it cannot
    introduce an R7 violation in isolation.
    """
    try:
        parsed = tomllib.loads(manifest_text)
    except (tomllib.TOMLDecodeError, ValueError):
        return None
    package = parsed.get("package")
    if not isinstance(package, dict):
        return None
    name = package.get("name")
    return name if isinstance(name, str) else None


def member_package_names(repo: Path) -> frozenset[str]:
    """Every published `[package] name` declared by any manifest under `repo`.

    Used to build the package-to-member mapping the architecture test
    consumes. Walks every Cargo.toml under the repo (via
    [`cargo_manifests`]) and returns the union of their `[package].name`
    values, restricted to crates with `publish != false`. A workspace
    root's own `[package]` is excluded (it has none), so a single-crate
    member's set has exactly one entry and a multi-crate member's set
    has one per published workspace member.

    The publish filter matters because several members carry an
    `xtask` scaffolding crate (`publish = false`); their `[package]
    name` is `xtask` in every case, so including them would manufacture
    a fake cross-member collision. Unpublished scaffolding never enters
    the registry graph, so it cannot be the endpoint of an R7 edge.
    """
    out: set[str] = set()
    for manifest in cargo_manifests(repo):
        text = _cached_text(manifest)
        if text is None:
            continue
        try:
            parsed = tomllib.loads(text)
        except (tomllib.TOMLDecodeError, ValueError):
            continue
        package = parsed.get("package")
        if not isinstance(package, dict):
            continue
        if package.get("publish", True) is False:
            continue
        name = package.get("name")
        if isinstance(name, str):
            out.add(name)
    return frozenset(out)


def runtime_dependency_names(manifest_text: str) -> frozenset[str]:
    """Return the crates a manifest declares as runtime dependencies.

    Covers `[dependencies]` and every `[target.<cfg>.dependencies]`, and
    deliberately excludes the dev, build, and workspace-declaration tables,
    and every manifest [`is_measurement_harness`] identifies. Returns an empty
    set for a manifest that does not parse, so a malformed file is reported by
    the manifest checks rather than silently counted here.
    """
    try:
        parsed = tomllib.loads(manifest_text)
    except (tomllib.TOMLDecodeError, ValueError):
        return frozenset()
    if is_measurement_harness(parsed):
        return frozenset()

    names: set[str] = set()
    section = parsed.get("dependencies")
    if isinstance(section, dict):
        names.update(section)
    targets = parsed.get("target")
    if isinstance(targets, dict):
        for cfg in targets.values():
            if isinstance(cfg, dict):
                section = cfg.get("dependencies")
                if isinstance(section, dict):
                    names.update(section)
    return frozenset(names)


_STORES: list[Path] | None = None


def _object_stores() -> list[Path]:
    """The live checkouts a cited hash may name, enumerated once per process.

    Content may be an archived snapshot (no object store), so resolution
    always reads the live root and member checkouts under `ROOT`.
    """
    global _STORES
    if _STORES is None:
        _STORES = board_lint.object_stores(ROOT)
    return _STORES


def scan_repo(
    repo: Path,
    live_repo: Path | None = None,
    member_for_package: dict[str, str] | None = None,
    revision: str | None = None,
    member: str | None = None,
    config_root: Path | None = None,
) -> dict[str, int]:
    """Count every debt class in `repo`'s content.

    `live_repo` is the checkout whose registration state the live-only
    classes read (`excess_worktrees` and the lane-placement classes from
    `.git/worktrees`, `target_forks` from the directory listing) when `repo`
    is an archived snapshot of a recorded revision rather than the checkout
    itself.

    `member_for_package` maps each `[package] name` to the member
    repository it lives under; the architecture test uses it to
    distinguish intra-repository composition (allowed) from
    cross-member boundary coupling and closure edges. When `None`, the
    member-level classification is skipped and only the package-level
    rule runs — the recorded-revision snapshot path passes `None`
    because it has no archive-wide mapping.
    """
    live_repo = live_repo or repo
    config_root = config_root or ROOT
    _clear_scan_caches()
    c = dict.fromkeys(CLASSES, 0)
    has_cargo = (repo / "Cargo.toml").is_file()
    if revision is None:
        manifests = list(cargo_manifests(repo))
        source_paths = None
        orphan_source_paths = None
    else:
        manifests, source_paths, orphan_source_paths = _snapshot_source_census(repo, member)
    executable_dirs = executable_source_dirs(repo, manifests)

    sources = (
        rust_files(repo)
        if source_paths is None
        else (
            (
                path,
                any(_is_testish_path_part(part) for part in path.parent.parts)
                or declared_cfg_test(path),
            )
            for path in source_paths
        )
    )
    for path, testish in sources:
        text = _cached_text(path)
        if text is None:
            continue
        # Test sidecars under `src/` are commonly named `tests_*.rs` (or
        # `tests.rs`). Their parent manifest carries the cfg gate, so the
        # filename convention is the only signal available without building a
        # full module graph.
        production_testish = testish or path.stem == "tests" or path.stem.startswith("tests_")
        lines = text.count("\n") + 1
        if lines > 500:
            c["oversized_files"] += 1
        if path.name in ("lib.rs", "mod.rs"):
            if not production_testish and manifest_body_lines(text) > 20:
                c["manifest_implementation"] += 1
            if path.name == "lib.rs" and "deny(missing_docs" not in text \
                    and "forbid(missing_docs" not in text and not production_testish:
                c["missing_deny_docs"] += 1
        if path.stem in ("utils", "helpers", "misc", "common"):
            c["junk_drawer_modules"] += 1

        if production_testish and not testish:
            # A sidecar's whole file is test-only for production-debt classes,
            # but preserve the existing inline cfg split for test-debt counts
            # so reclassifying the file does not manufacture new assertions.
            _, test = split_test_region(text)
            prod = ""
        else:
            prod, test = ("", text) if testish else split_test_region(text)
        is_bin = path.name == "main.rs" or "bin" in path.parts or \
            "benches" in path.parts or any(
                source in path.parents for source in executable_dirs
            )
        # Every class that counts a *code* token reads `prod_code`, the
        # comment-free production text, never the raw `prod` region. Two
        # reasons, both measured: doc-comment bodies are doctests, so a
        # `.unwrap()` inside a `///` example is documentation, not a
        # production panic (23 such "unwraps" were reported for a repo whose
        # workspace denies `unwrap_used` outright); and prose *about* a token
        # is not a use of it — a doc comment arguing against `SeqCst` raised
        # that class, and 45 of moirai's 80 recorded sites were comment text
        # (audit §3.3). `unwrap_production`, `seqcst_production`,
        # `print_dbg` and `scattered_containers` are the four such classes,
        # and all four read this one region so the rule cannot be
        # re-introduced on a fifth.
        prod_code = _stripped(prod)
        c["unwrap_production"] += prod_code.count(".unwrap()")
        c["allow_sites"] += prod.count("#[allow(")
        c["crate_level_allows"] += len(CRATE_LEVEL_ALLOW.findall(prod))
        c["seqcst_production"] += len(SEQCST.findall(prod_code))
        c["markers"] += len(MARKER.findall(prod))
        c["reexport_shims"] += reexport_shims(prod)
        c["type_suffixed_fns"] += sum(
            1 for m in FN_DEF.finditer(prod)
            if _is_type_suffixed_clone(m.group(1))
        )
        c["commented_out_code"] += sum(
            1 for ln in prod.splitlines() if COMMENTED_CODE.match(ln)
        )
        if not is_bin:
            # Over the comment-free region, for the same reason
            # `unwrap_production` reads it: a `println!` inside a
            # `//! ```ignore` example (consus-zarr's chunk-key loop) is
            # documentation prose, not library debug output.
            hits = len(PRINT_DBG.findall(prod_code))
            # Exempt `println!("cargo:...")` in build.rs — the canonical
            # Cargo build-script protocol.  These are required build
            # instructions, not debug print debt.
            if path.name == "build.rs" and hits:
                hits -= len(CARGO_PROTOCOL_PRINT.findall(prod_code))
            c["print_dbg"] += hits
            # ATLAS-ARCH-008: pointer-scattered `Vec<Vec<_>>` containers on
            # production traversal paths. Shares `VEC_VEC` with
            # atlas_scattered_containers_classify.py's site classifier
            # rather than a second regex definition, and the same is_bin
            # exclusion print_dbg uses, since the classifier's own
            # test/bench/example split excludes non-production sites.
            c["scattered_containers"] += len(VEC_VEC.findall(prod_code))
        c["lane_kernel_uninlined"] += count_lane_kernel_uninlined(prod)
        c["existence_only_assertions"] += len(EXISTENCE_ONLY.findall(test))
        c["sleep_synced_tests"] += len(SLEEP.findall(test))

    c["root_sprawl"], c["root_sprawl_untracked"] = count_root_sprawl(
        repo, live_repo, member
    )
    c["excess_worktrees"] = count_excess_worktrees(live_repo)
    c["worktrees_outside_lane_root"], c["detached_lanes"] = count_lane_placement(
        live_repo
    )
    c["target_forks"] = sum(1 for e in live_repo.iterdir() if is_cargo_target_dir(e))
    c["gitattributes_missing"] = lf_policy_missing(repo)
    # A member carries no lockfile checker (board item
    # ATLAS-LOCKFILE-CHECKER-SINGLE-SOURCE): the stack's copy is the one
    # checker, and a member's is a second source of it. Counted by content so
    # a moved or renamed copy cannot fall out of the ratchet (board item
    # ATLAS-LOCKFILE-COPY-COUNT-CONTENT). Read from `repo`, the recorded
    # revision's content, so a checkout behind or ahead of its gitlink does
    # not change what the gitlink counts as.
    c["member_lockfile_copies"] = count_member_lockfile_copies(repo)
    c["crlf_stored_blobs"] = count_crlf_stored_blobs(
        repo, live_repo=live_repo, revision=revision
    )
    c.update(artifact_budget.counts(repo))
    c["unresolved_references"] = board_lint.count_unresolved(repo, _object_stores())
    c.update(board_lint.board_schema_counts(repo))
    c.update(board_lint.ladder_counts(repo))
    # The shared-cache budget is stack-level, not per-member: the policy file
    # must exist and name this member's routed target dir (the root
    # `.cargo/config.toml` [build] target-dir) for the member to count as
    # covered. A member that builds into an unmanaged directory is outside
    # every eviction cadence by construction.
    if has_cargo:
        config = config_root / ".cargo" / "config.toml"
        routed = False
        if config.is_file():
            match = TARGET_DIR_SETTING.search(config.read_text(errors="replace"))
            routed = match is not None and Path(match.group(1)).name == "target"
        policy = config_root / "scripts" / "data" / "atlas-cache-retention.toml"
        if not routed or not policy.is_file():
            c["cache_retention_policy_missing"] = 1
    c["orphan_modules"] = count_orphan_modules(
        repo, manifests, orphan_source_paths
    )
    if has_cargo:
        nx = repo / ".config" / "nextest.toml"
        nx_text = nx.read_text(errors="replace") if nx.is_file() else ""
        if not ("slow-timeout" in nx_text):
            c["nextest_budget_missing"] = 1
        # A nonzero `retries` reruns a test that already failed and reports the
        # later outcome, so a flake passes the gate with its cause never found.
        # Count every offending profile, not just the file, so the number names
        # how much of the surface hides a failure.
        c["nextest_retries_nonzero"] += count_nonzero_nextest_retries(nx_text)
        manifest = (repo / "Cargo.toml").read_text(errors="replace")
        if "[workspace]" in manifest and not WORKSPACE_LINTS_TABLE.search(manifest):
            c["workspace_lints_missing"] = 1
        if not (repo / "Cargo.lock").is_file():
            c["missing_cargo_lock"] = 1
        else:
            c["lockfile_duplicate_crates"] = count_lockfile_duplicate_crates(repo / "Cargo.lock")
    for manifest in manifests:
        text = _cached_text(manifest)
        if text is None:
            continue
        c["substrate_contract_violations"] += len(
            runtime_dependency_names(text) & PROHIBITED_SUBSTRATE
        )
        c["bare_git_dependency"] += count_bare_git_dependencies(text)
        if _classify_balance_edge is not None and (
            _BALANCE_DOMAINS or _MEMBER_BALANCE_DOMAINS or _CLOSURE_DOMAINS
        ):
            consumer = member_package_name(text)
            if consumer is not None:
                deps = runtime_dependency_names(text)
                # Package-level rule: catch direct edges where both
                # endpoints are named in `BALANCE_DOMAINS` (the scan's
                # per-crate keying). The membership test gates the
                # inner loop on a non-empty boundary set so a stack
                # with no balance packages spends nothing.
                if _BALANCE_DOMAINS:
                    for provider in deps & _BALANCE_DOMAINS:
                        if _classify_balance_edge(
                            _BalanceEdge(consumer=consumer, provider=provider)
                        ).is_violation():
                            c["balance_domain_edges"] += 1
                # Member-level rule: catch cross-balance-member edges
                # that the package-level rule misses because
                # `CFDrs`/`kwavers`/`helios` are multi-crate workspaces
                # and only one of their crates sits in `BALANCE_DOMAINS`.
                # The same map classifies balance-to-closure edges as
                # sanctioned `closure_provider` edges. The
                # same-repository exemption in
                # `classify_member_edge` keeps intra-member composition
                # edges out of the count.
                if _classify_balance_member_edge is not None and (
                    member_for_package is not None
                ):
                    for provider in deps:
                        if _classify_balance_member_edge(
                            _BalanceEdge(consumer=consumer, provider=provider),
                            member_for_package,
                        ).is_violation():
                            c["balance_domain_edges"] += 1
    scan_workflows(repo, c)
    _clear_scan_caches()
    return c


def materialize_member(
    provider: Path, expected: str, scratch: Path
) -> tuple[Path, Path]:
    """Return `(content, live)` for a provider whose recorded gitlink is `expected`.

    The recorded revision is always materialized from its Git tree into
    `scratch`, even when the checkout appears clean. Returning a live checkout
    would let a concurrent write change the bytes after the revision was
    selected and would make the scan non-deterministic.
    """
    try:
        content = link_snapshot(provider, expected, scratch)
    except RuntimeError as exc:
        try:
            fetched = execute_git(
                provider,
                ("fetch", "--quiet", "origin"),
                timeout=FETCH_TIMEOUT_SECONDS,
            )
        except GitProcessError as fetch_exc:
            raise RuntimeError(
                f"repos/{provider.name}: recorded gitlink {expected[:12]} is not in the "
                f"provider's object store: fetch failed: {fetch_exc}"
            ) from fetch_exc
        if fetched.returncode:
            detail = fetched.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"repos/{provider.name}: recorded gitlink {expected[:12]} is not in the "
                f"provider's object store: fetch failed: {detail or 'unknown Git error'}"
            ) from exc
        try:
            content = link_snapshot(provider, expected, scratch)
        except RuntimeError as retry_exc:
            raise RuntimeError(
                f"repos/{provider.name}: recorded gitlink {expected[:12]} is not in the "
                f"provider's object store: {retry_exc}"
            ) from retry_exc
    return content, provider


def link_snapshot(checkout: Path, revision: str, scratch: Path) -> Path:
    """Materialize `revision` of `checkout` under `scratch` from Git blobs.

    A temporary index reads the requested tree and `checkout-index` writes
    independent files. Hard-linking the live checkout would let a later
    working-tree write mutate the supposed revision snapshot, so every file
    comes from the requested Git tree. Untracked and ignored files never enter,
    and the checkout's index is not touched.
    """
    listing = git_output("ls-tree", "-r", "-z", "--full-tree", revision, cwd=checkout)
    tracked: list[tuple[str, str]] = []
    for entry in filter(None, listing.split("\0")):
        meta, path = entry.split("\t", 1)
        mode = meta.split(" ", 1)[0]
        if mode != "160000":
            tracked.append((mode, path))
    content = scratch / checkout.name
    # One directory per materialization. The same checkout can be
    # materialized twice into one scratch -- a root push materializes the
    # pushed content and the baseline config root, and both name the
    # checkout's directory -- and one shared directory would either raise
    # `FileExistsError` (Windows) or merge two revisions into one tree.
    disambiguator = 0
    while content.exists():
        disambiguator += 1
        content = scratch / f"{checkout.name}-{disambiguator}"
    content.mkdir(parents=True)
    fd, index_path = tempfile.mkstemp(prefix="atlas-snapshot-index-")
    os.close(fd)
    try:
        env = dict(os.environ, GIT_INDEX_FILE=index_path)
        for args in (
            ("read-tree", revision),
            ("checkout-index", "--all", f"--prefix={content.as_posix()}/"),
        ):
            result = execute_git(
                checkout, args, env=env, timeout=ARCHIVE_TIMEOUT_SECONDS
            )
            if result.returncode:
                detail = result.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(
                    f"{checkout}: {args[0]} at {revision[:12]} failed: {detail}"
                )
    except GitProcessError as exc:
        raise RuntimeError(f"{checkout}: cannot write {revision[:12]}: {exc}") from exc
    finally:
        os.unlink(index_path)
    (content / ".git").write_text(f"gitdir: archived {revision}\n", encoding="utf-8")
    return content


def scan_member(
    stack_root: Path, name: str, root_revision: str | None
) -> dict[str, int]:
    """Scan one registered member at the gitlink `root_revision` records.

    `None` scans the live checkout as it is (`--worktree`). A pre-push gate
    judging a pin advance passes the pushed tip: the live checkout in a
    shared tree holds whatever a peer left there, so scanning it judged a
    revision nobody was pushing (2026-09-18: a moirai advance that cleared
    both of its ratchet violations was refused for the stale pin's).
    """
    member = stack_root / "repos" / name
    if root_revision is None:
        return scan_repo(member)
    expected = gitlink_revision(root_revision, f"repos/{name}", stack_root)
    with tempfile.TemporaryDirectory(prefix="atlas-conformance-") as scratch:
        content, live = materialize_member(member, expected, Path(scratch))
        config_root, _ = materialize_member(
            stack_root, root_revision, Path(scratch)
        )
        return scan_repo(
            content,
            live_repo=live,
            revision=expected,
            member=name,
            config_root=config_root,
        )


def scan_stack(
    stack_root: Path = ROOT, root_revision: str | None = None
) -> dict[str, dict[str, int]]:
    """Scan every registered member.

    With `root_revision`, each member is scanned at the gitlink that revision
    records from materialized Git snapshots (`materialize_member`). Without it,
    the live trees are scanned as they are (`--worktree`). A registered member with no
    recorded gitlink (promotion mid-flight) is skipped with a stderr
    warning before the materialization gate: it has no pinned revision
    to measure, a clean checkout has no directory for it at all, and one
    unlinked member must not abort the fleet scan.
    """
    out = {}
    member_root = stack_root / "repos"
    members = registered_member_names(
        stack_root, root_revision if root_revision is not None else None
    )
    meta = dict.fromkeys(CLASSES, 0)
    if member_root.is_dir() and root_revision is not None:
        # Drop registered-but-never-linked members BEFORE the
        # materialization gate below: a promotion mid-flight has no pinned
        # revision to archive, and a clean checkout has no directory for it
        # at all, so the gate would abort the whole fleet scan on the
        # missing checkout. Only the "not a gitlink" case skips — a git
        # failure still raises, so a broken object store can never pass
        # as an unlinked member.
        linked = set()
        for name in sorted(members):
            try:
                gitlink_revision(root_revision, f"repos/{name}", stack_root)
                linked.add(name)
            except RuntimeError as exc:
                if "is not a gitlink" not in str(exc):
                    raise
                print(
                    f"warning: no recorded gitlink; skipping unmeasured "
                    f"member: {name}",
                    file=sys.stderr,
                )
        members = linked
    if member_root.is_dir():
        repos = require_materialized_providers(stack_root, members)
        if repos:
            with tempfile.TemporaryDirectory(prefix="atlas-conformance-") as scratch:
                stack_content = stack_root
                if root_revision is not None:
                    stack_expected = git_output(
                        "rev-parse", f"{root_revision}^{{commit}}", cwd=stack_root
                    ).strip()
                    stack_content, _ = materialize_member(
                        stack_root, stack_expected, Path(scratch)
                    )
                targets = []
                targeted: list[Path] = []
                skipped = []
                for repo in repos:
                    if root_revision is None:
                        targets.append((repo, repo, None))
                        targeted.append(repo)
                        continue
                    try:
                        expected = gitlink_revision(root_revision, f"repos/{repo.name}", stack_root)
                    except RuntimeError:
                        # A registered member with no recorded gitlink is a
                        # promotion mid-flight (its `.gitmodules` entry landed
                        # before the submodule was added). It has no pinned
                        # revision to archive, so there is nothing honest to
                        # measure — but that must not blind the whole fleet
                        # scan. Skip it loudly; the promotion item, not the
                        # gate, owns registration.
                        skipped.append(repo.name)
                        continue
                    materialized = materialize_member(repo, expected, Path(scratch))
                    targets.append((*materialized, expected))
                    targeted.append(repo)
                if skipped:
                    print(
                        f"warning: no recorded gitlink; skipping unmeasured "
                        f"member(s): {', '.join(sorted(skipped))}",
                        file=sys.stderr,
                    )
                # The architecture test consumes a package-to-member
                # mapping (every `[package] name` to the repository
                # that owns it) to distinguish intra-repository
                # composition from cross-balance-member coupling. The
                # mapping is built from the live trees (each target's
                # workspace) before the parallel scan starts, so each
                # worker receives the same global view — the mapping is
                # shared read-only and never mutated per-repo. When
                # the rule module is missing the mapping is empty and
                # the member-level classification silently no-ops.
                #
                # Balance and closure members contribute packages to the
                # mapping. Other members may legitimately be duplicated
                # (the `xtask` scaffolding crate is the textbook case:
                # CFDrs and apollo both carry one), and R7 does not
                # classify edges through them.
                boundary_members = _MEMBER_BALANCE_DOMAINS | _CLOSURE_DOMAINS
                member_for_package: dict[str, str] = {}
                for target in targets:
                    content_path = target[0]
                    member_name = target[1].name
                    if member_name not in boundary_members:
                        continue
                    for package in member_package_names(content_path):
                        existing = member_for_package.get(package)
                        if existing is not None and existing != member_name:
                            raise RuntimeError(
                                f"package {package!r} is published by "
                                f"both {existing!r} and {member_name!r}"
                            )
                        member_for_package[package] = member_name

                # Four workers match the smallest hosted runner while avoiding
                # unbounded parallel metadata and filesystem traversal.
                worker_count = min(MAX_SCAN_WORKERS, len(repos))
                with ThreadPoolExecutor(max_workers=worker_count) as executor:
                    counts_by_repo = executor.map(
                        lambda target: scan_repo(
                            target[0],
                            live_repo=target[1],
                            member_for_package=member_for_package,
                            revision=target[2],
                            # The snapshot's directory carries a
                            # disambiguator when one checkout is
                            # materialized twice into one scratch, so the
                            # member's identity is named here rather than
                            # read back from the path.
                            member=target[1].name,
                            config_root=stack_content,
                        ),
                        targets,
                    )
                    for repo, counts in zip(targeted, counts_by_repo, strict=True):
                        out[repo.name] = counts
                meta["member_gate_versions"] = _gate_version_count(
                    stack_root, stack_content, [target[0] for target in targets],
                )
    # The meta row measures the revision, as every member row does: a clean
    # checkout at that commit is its own snapshot and anything else is
    # archived (`materialize_member`). Reading the live tree let a checkout
    # holding an older branch report a phantom `unresolved_references` raise
    # (123 -> 127) against a baseline measured at `origin/main`.
    with tempfile.TemporaryDirectory(prefix="atlas-meta-") as scratch:
        expected = None
        content = stack_root
        if root_revision is not None:
            expected = git_output(
                "rev-parse", f"{root_revision}^{{commit}}", cwd=stack_root
            ).strip()
            content, _ = materialize_member(stack_root, expected, Path(scratch))
        namespace_root = content / "repos"
        namespace_ignored = (
            frozenset() if root_revision is not None else git_ignored_paths(stack_root)
        )
        if namespace_root.is_dir():
            for repo in sorted(namespace_root.iterdir()):
                if (
                    repo.is_dir()
                    and not repo.name.startswith(".")
                    and repo.name not in members
                    and not is_under_ignored_path(repo, namespace_ignored)
                ):
                    meta["member_namespace_pollution"] += 1
        meta["root_sprawl"], meta["root_sprawl_untracked"] = count_root_sprawl(
            content, live_repo=stack_root, member="<meta>"
        )
        meta["gitattributes_missing"] = lf_policy_missing(content)
        meta["crlf_stored_blobs"] = count_crlf_stored_blobs(
            content, live_repo=stack_root, revision=expected
        )
        meta.update(artifact_budget.counts(content))
        meta["unresolved_references"] = board_lint.count_unresolved(content, _object_stores())
        meta.update(board_lint.board_schema_counts(content))
        meta.update(board_lint.ladder_counts(content))
        scan_workflows(content, meta)
    # Output roots are untracked directories: a statement about this
    # checkout, never about a revision.
    meta["second_output_root"] = count_second_output_roots(stack_root)
    out["<meta>"] = meta
    return out


def report(results: dict[str, dict[str, int]]) -> None:
    """Print each ratcheted class with its total and worst offenders.

    Indexing is total in both directions, because neither side of the
    mapping is guaranteed to match `CLASSES`. A counts dict may carry
    more: `<meta>` folds in the artifact budget, whose `items_over_budget`
    is reported and never gated, so it is deliberately not a class -- and
    an unguarded `totals[k] += v` made every `report` run die on it. A
    counts dict may also carry less: a partial fixture, or a baseline
    written before a class existed, omits keys a full scan produces.
    Either shape is data to render, not a crash.
    """
    totals = dict.fromkeys(CLASSES, 0)
    for counts in results.values():
        for k, v in counts.items():
            if k in totals:
                totals[k] += v
    width = max(len(k) for k in CLASSES)
    print(f"{'class':<{width}}  total  worst offenders")
    for k in CLASSES:
        worst = sorted(
            ((r, c[k]) for r, c in results.items() if c.get(k)),
            key=lambda t: -t[1],
        )[:3]
        offenders = ", ".join(f"{r}={n}" for r, n in worst) or "-"
        print(f"{k:<{width}}  {totals[k]:>5}  {offenders}")


def render_baseline(results: dict[str, dict[str, int]]) -> str:
    """The exact on-disk form of the committed baseline.

    Sole owner of the artifact's formatting, because a generator that does
    not reproduce its own committed output is not idempotent: `generate`
    wrote `indent=1` against a file committed at `indent=2`, so every
    baseline change arrived as a ~1500-line whole-file diff. A single
    laundered count is invisible in a diff that size -- which is how
    `e9c5821`'s `ritk/print_dbg: 12 -> 17` passed review. Pinned by a test
    against the committed file.
    """
    return json.dumps(results, indent=2, sort_keys=True) + "\n"


# The artifact checker reports per-item overages for guidance only. Keep
# the raw count in reports without giving it a debt ceiling or a ratchet row.
ADVISORY_COUNT_CLASSES = frozenset({"items_over_budget"})


def baseline_raises(
    previous: dict[str, dict[str, int]],
    current: dict[str, dict[str, int]],
) -> list[tuple[str, str, int, int]]:
    """Every gated (repo, class, was, now) with an increased count.

    A repo or class absent from `previous` is not a raise: it has no recorded
    value to exceed, so a newly measured repo or a newly added detector class
    enters at whatever it measures.
    """
    raises = []
    for repo, counts in sorted(current.items()):
        for cls, value in sorted(counts.items()):
            if cls in ADVISORY_COUNT_CLASSES:
                continue
            was = previous.get(repo, {}).get(cls)
            if was is not None and value > was:
                raises.append((repo, cls, was, value))
    return raises


# The classes `count_debt` reads from the live checkout rather than from the
# scanned revision. A fresh CI checkout has neither a stray `target/` nor a
# linked worktree, so these measure zero there by construction -- every
# committed baseline records zero for all of them -- while one lane, one
# forked cache, or one legacy `run-output/`-style tree makes one nonzero on a
# developer's machine. They are real debt and still fail a local run; they
# are simply not a statement about repository content, and reporting them in
# the same list made a forked cache read as a ratchet regression.
HOST_OBSERVED_CLASSES = (
    "target_forks",
    "excess_worktrees",
    "worktrees_outside_lane_root",
    "detached_lanes",
    "root_sprawl_untracked",
    "second_output_root",
)


# Classes whose value depends on which object stores a scan has, not on the
# scanned tree alone. `unresolved_references` resolves cited hashes against the
# root and every registered member (`board_lint.incomplete_stores`); a scan
# missing any of them, a member's own pull-request checkout above all, counts
# every citation into the missing history as unresolved. Reported there, never
# ratcheted: the umbrella `atlas-conformance` job holds full history for every
# member and gates it.
STORE_DEPENDENT_CLASSES = ("unresolved_references",)


def split_store_dependent(
    results: dict[str, dict[str, int]], incomplete: list[str]
) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, int]]]:
    """Split `results` into the gated counts and the store-dependent ones.

    With every stack store present (`incomplete` empty) nothing is split off.
    """
    if not incomplete:
        return results, {}
    gated: dict[str, dict[str, int]] = {}
    ungated: dict[str, dict[str, int]] = {}
    for repo, counts in results.items():
        gated[repo] = {c: v for c, v in counts.items() if c not in STORE_DEPENDENT_CLASSES}
        held = {c: v for c, v in counts.items() if c in STORE_DEPENDENT_CLASSES}
        if held:
            ungated[repo] = held
    return gated, ungated


def not_gated_line(
    ungated: dict[str, dict[str, int]], incomplete: list[str]
) -> str:
    """The one line naming each class held out of the ratchet and why."""
    measured = ", ".join(
        f"{repo}/{cls}={value}"
        for repo, counts in sorted(ungated.items())
        for cls, value in sorted(counts.items())
    )
    return (
        f"NOT GATED {', '.join(STORE_DEPENDENT_CLASSES)}: needs every stack "
        "member's history; gated by the umbrella atlas-conformance job "
        f"(missing or shallow stores: {', '.join(incomplete)}); measured "
        f"against the stores present: {measured}"
    )


def ratchet_delta(
    baseline: dict[str, dict[str, int]],
    results: dict[str, dict[str, int]],
) -> tuple[list[str], list[str], list[str]]:
    """Return repository regressions, host-observed regressions, tightenings."""
    regressions, host, tightenings = [], [], []
    for repo, counts in results.items():
        for class_name, value in counts.items():
            if class_name in ADVISORY_COUNT_CLASSES:
                continue
            previous = baseline.get(repo, {}).get(class_name, 0)
            if value > previous:
                row = f"{repo}/{class_name}: {previous} -> {value}"
                if class_name in HOST_OBSERVED_CLASSES:
                    host.append(row)
                else:
                    regressions.append(row)
            elif value < previous:
                tightenings.append(f"{repo}/{class_name}: {previous} -> {value}")
    return regressions, host, tightenings


class HostStateIntent(Enum):
    """Whether host-observed rows are part of this scan's acceptance gate."""

    LIVE_AUDIT = "live_audit"
    REVISION_JUDGEMENT = "revision_judgement"


def host_state_gates(intent: HostStateIntent) -> bool:
    """Whether this machine's checkout state should fail the run.

    Host state gates an *audit of the working tree* and does not gate a
    *judgement about a revision*. The two are told apart by which revision
    the caller named:

    - `--revision <rev>` (the stack root revision) and `--member-revision
      <rev>` (a member's pushed commit) select committed content. Host state
      is reported but does not fail a judgement about that content.
    - The bare default scan, `--member-path` without `--member-revision`,
      and `--worktree` read live checkout state. For those, a forked `target/`
      or a stray lane is a real fact worth failing on. `--worktree` takes
      precedence over a named stack revision because it selects live trees.
      A CI runner measures zero for host state by construction, which is why
      every committed baseline records zero.

    Refusing a *push* over host state refuses it on a peer's state. Observed
    on atlas PR #341: `debt_gate` in `.githooks/pre-push` ran
    `check --repo leto --revision <tip>` over a pin advance, which materializes
    leto from the gitlink, and the run failed on `leto/excess_worktrees` -- a
    lane a live peer had been working in for two hours -- carrying
    `0 regression(s), 0 tightening(s)`. The same shape reached a member's own
    pre-push through `--member-revision`.
    """
    return intent is HostStateIntent.LIVE_AUDIT


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default="report",
                        choices=["report", "generate", "check"])
    parser.add_argument(
        "--revision",
        default=None,
        metavar="REV",
        help="scan this root Git revision and its recorded provider gitlinks "
        "(default HEAD). Naming a revision marks the run as a judgement "
        "about that revision, which is what both pre-push gates do, so host "
        "state -- this machine's lanes, forked caches, scratch files -- is "
        "reported but does not fail it unless --worktree or a live "
        "--member-path selects checkout content.",
    )
    parser.add_argument(
        "--worktree",
        action="store_true",
        help="scan the live member trees as they are, including uncommitted "
             "changes, instead of the gitlinks the root revision records",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON instead of the summary table",
    )
    parser.add_argument(
        "--repo",
        metavar="NAME",
        help="scan only this provider repo, at the gitlink --revision records "
             "(its live tree with --worktree); bypasses the clean-stack gate",
    )
    parser.add_argument(
        "--member-path",
        metavar="DIR",
        type=Path,
        help="with --repo, scan DIR as that member instead of repos/<name>. "
             "This is how a member gates itself: its own checkout is the "
             "content, and atlas's committed baseline row for --repo is what "
             "the counts are judged against, so a raise fails the member's "
             "own pull request instead of the stack's next pin advance. "
             "unresolved_references needs every stack member's history, which "
             "a member checkout lacks: wherever a registered member or the "
             "root is missing or shallow it is reported, not gated",
    )
    parser.add_argument(
        "--member-revision",
        metavar="REV",
        help="with --member-path, scan commit REV of that checkout instead of "
             "its working tree. A pre-push gate passes the pushed tip: a shared "
             "checkout holds whatever branch and dirt a peer left there, which "
             "is no revision anyone is pushing. Host-observed rows are reported "
             "but do not fail the check, since REV does not contain them",
    )
    parser.add_argument(
        "--baseline-rev",
        metavar="REV",
        help="judge against the baseline committed at atlas revision REV "
             "instead of the working copy, which a peer's uncommitted "
             "regeneration or a checked-out branch can make any value",
    )
    parser.add_argument(
        "--accept-raises",
        metavar="REASON",
        help="permit `generate` to raise counts above the committed baseline, "
             "recording REASON. Only a detector change legitimately raises a "
             "count; absorbing a code regression is what the ratchet exists to "
             "prevent, so this must never be used to clear a failing check",
    )
    args = parser.parse_args()
    mode = args.mode
    if args.member_path is not None and not args.repo:
        print("--member-path names the member's content; --repo names whose "
              "baseline row to judge it against, so both are required",
              file=sys.stderr)
        return 2
    if args.member_revision is not None and args.member_path is None:
        print("--member-revision names a commit of the --member-path checkout; "
              "give both", file=sys.stderr)
        return 2
    if args.worktree and args.member_revision is not None:
        print("--worktree selects checkout content and cannot be combined "
              "with --member-revision", file=sys.stderr)
        return 2
    if mode == "generate" and args.repo:
        print("refusing to generate a baseline from a single repo; omit --repo",
              file=sys.stderr)
        return 2
    try:
        if args.repo and args.member_path is not None:
            member = args.member_path.resolve()
            if not member.is_dir():
                print(f"no such member path: {member}", file=sys.stderr)
                return 2
            # The member's own checkout is the content; no gitlink is involved,
            # so neither the provider-materialisation gate nor a root revision
            # applies here.
            if args.member_revision is None:
                results = {args.repo: scan_repo(member, member=args.repo)}
            else:
                pushed = git_output(
                    "rev-parse", "--verify", f"{args.member_revision}^{{commit}}",
                    cwd=member,
                ).strip()
                # Inside the member's own git directory: the checkout's volume,
                # so the snapshot's links form, and outside its working tree.
                store = member / git_output(
                    "rev-parse", "--git-common-dir", cwd=member
                ).strip()
                with tempfile.TemporaryDirectory(
                    prefix="atlas-conformance-", dir=store
                ) as scratch:
                    content = link_snapshot(member, pushed, Path(scratch))
                    baseline_root = args.baseline_rev or "HEAD"
                    config_root, _ = materialize_member(
                        ROOT, baseline_root, Path(scratch)
                    )
                    results = {args.repo: scan_repo(
                        content,
                        live_repo=member,
                        revision=pushed,
                        member=args.repo,
                        config_root=config_root,
                    )}
        elif args.repo:
            member = ROOT / "repos" / args.repo
            if not member.is_dir():
                print(f"no such provider repo: {args.repo}", file=sys.stderr)
                return 2
            require_materialized_providers(ROOT, {args.repo})
            root_revision = None if args.worktree else git_output(
                "rev-parse", "--verify", f"{args.revision or 'HEAD'}^{{commit}}"
            ).strip()
            results = {args.repo: scan_member(ROOT, args.repo, root_revision)}
        elif args.worktree:
            results = scan_stack(ROOT)
        else:
            root_revision = git_output(
                "rev-parse", "--verify", f"{args.revision or 'HEAD'}^{{commit}}"
            ).strip()
            results = scan_stack(ROOT, root_revision)
    except RuntimeError as exc:
        print(f"conformance scan unavailable: {exc}", file=sys.stderr)
        return 2

    if mode == "report":
        if args.json:
            print(json.dumps(results, indent=1, sort_keys=True))
        else:
            report(results)
        return 0
    if mode == "generate":
        # A ratchet whose baseline can be rewritten upward is not a ratchet.
        # `check` already refuses a raise; without the same rule here, any
        # failing check can be cleared by running `generate`, which satisfies
        # the gate's form while inverting its purpose. Observed once:
        # e9c5821 lifted ritk/print_dbg 12 -> 17 under the description
        # "update baseline after ... advances".
        #
        # A detector change is the one legitimate raise (generator contract:
        # changing a detector regenerates the baseline in the same change),
        # so the escape hatch exists -- but it is explicit, it names a reason,
        # and it is loud.
        # The host-observed classes describe this machine, not the stack.
        # They have been zero in every committed baseline only because
        # generation happened to run on a fresh checkout; generating from a
        # developer's tree would otherwise record one lane or one forked cache
        # as the stack's permitted debt, and the ratchet would then defend it.
        # Zeroing them before the raise check also keeps a peer's scratch file
        # from blocking every tightening the stack has earned.
        recorded = {
            repo: {
                cls: (0 if cls in HOST_OBSERVED_CLASSES else value)
                for cls, value in counts.items()
            }
            for repo, counts in results.items()
        }
        raises = []
        if BASELINE.is_file():
            raises = baseline_raises(json.loads(BASELINE.read_text()), recorded)
        if raises and not args.accept_raises:
            print("refusing to raise the baseline; the ratchet only decreases:",
                  file=sys.stderr)
            for repo, cls, was, value in raises:
                print(f"  RAISE {repo}/{cls}: {was} -> {value}", file=sys.stderr)
            print("\nFix the debt, or -- if a detector changed and this is the "
                  "generator contract, not a regression --\nre-run with "
                  "--accept-raises 'why the detector changed'.", file=sys.stderr)
            return 2
        if raises:
            print(f"baseline raised, reason: {args.accept_raises}")
            for repo, cls, was, value in raises:
                print(f"  RAISE {repo}/{cls}: {was} -> {value}")
        BASELINE.write_text(render_baseline(recorded), newline="\n")
        print(f"baseline written: {BASELINE.relative_to(ROOT)}")
        if args.json:
            print(render_baseline(results), end="")
        else:
            report(results)
        return 0

    if args.baseline_rev:
        try:
            base = json.loads(git_output(
                "show", f"{args.baseline_rev}:{BASELINE.relative_to(ROOT).as_posix()}",
                cwd=ROOT,
            ))
        except RuntimeError as exc:
            print(f"baseline at {args.baseline_rev} unavailable: {exc}", file=sys.stderr)
            return 2
    elif not BASELINE.is_file():
        print("no committed baseline; run `generate` first", file=sys.stderr)
        return 1
    else:
        base = json.loads(BASELINE.read_text())
    incomplete = board_lint.incomplete_stores(ROOT)
    gated, ungated = split_store_dependent(results, incomplete)
    _, _, tightenings = ratchet_delta(base, gated)
    bound = base
    regressions, host, _ = ratchet_delta(bound, gated)
    if args.member_path is not None:
        host_state_intent = (
            HostStateIntent.REVISION_JUDGEMENT
            if args.member_revision is not None
            else HostStateIntent.LIVE_AUDIT
        )
    elif args.revision is not None and not args.worktree:
        host_state_intent = HostStateIntent.REVISION_JUDGEMENT
    else:
        host_state_intent = HostStateIntent.LIVE_AUDIT
    host_gates = host_state_gates(host_state_intent)
    failed = bool(regressions or (host and host_gates))
    if args.json:
        print(json.dumps({
            "results": results,
            "regressions": regressions,
            "host_regressions": host,
            "tightenings": tightenings,
            "not_gated": ungated,
            "incomplete_stores": incomplete,
        }, indent=1, sort_keys=True))
        return 1 if failed else 0
    for repo, counts in sorted(results.items()):
        for cls in sorted(ADVISORY_COUNT_CLASSES):
            if value := counts.get(cls, 0):
                print(f"INFO: {repo}/{cls}={value} (report only)")
    if ungated:
        print(not_gated_line(ungated, incomplete))
    for t in tightenings:
        print(f"tightened (update baseline): {t}")
    # A `--worktree` scan measures whatever is checked out, and members of
    # this stack are routinely behind — eight of twenty-five were the day
    # this was added. The default path scans the recorded gitlinks
    # (`materialize_member`); `--worktree` is the deliberate live audit, so
    # every count it produces needs its provenance attached. Without this,
    # upstream-fixed debt reads as a fresh regression.
    stale = {}
    if args.worktree:
        for repo_name in {r.split("/", 1)[0] for r in regressions}:
            member = ROOT / "repos" / repo_name
            if member.is_dir():
                note = staleness_note(member)
                if note:
                    stale[repo_name] = note
    for r in regressions:
        print(f"RATCHET VIOLATION: {r}{stale.get(r.split('/', 1)[0], '')}")
    for r in host:
        print(f"HOST STATE: {r}")
    if host:
        print(
            "Host state is this machine's, not the repository's -- a CI "
            "checkout has neither, so these never reach the hosted gate. "
            "Sweep the tree or close the lane; do not regenerate the "
            "baseline over them."
            + ("" if host_gates else
               " They do not fail a revision scan, which judges only the "
               "revision's content.")
        )
    print(
        f"{len(regressions)} regression(s), {len(host)} host-state row(s), "
        f"{len(tightenings)} tightening(s)"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
