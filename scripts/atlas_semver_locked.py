#!/usr/bin/env python3
"""Attempt native SemVer analysis and retain exact locked-graph evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import process_tree
from atlas_git_process import archive, extract_archive, restamp_tree
from atlas_semver_tool import prepared_checker
COMMAND_SECONDS = 600
KNOWN_RESOLUTION_DIAGNOSTICS = (
    "failed to select a version for the requirement",
    "candidate versions found which didn't match",
    "location searched: Git repository",
)
def text(data: bytes | None) -> str:
    """Decode tool output without hiding malformed bytes."""
    return (data or b"").decode("utf-8", errors="replace")
def invoke(argv: list[str], cwd: Path, env: dict[str, str], timeout: float = COMMAND_SECONDS):
    """Run one command under Atlas's process-tree deadline."""
    return process_tree.run(
        argv, cwd=cwd, env=env, timeout=timeout,
        output_mode=process_tree.OutputMode.CAPTURE,
    )
def checked(argv: list[str], cwd: Path, env: dict[str, str], timeout: float = COMMAND_SECONDS):
    """Run a command and preserve both output streams on failure."""
    result = invoke(argv, cwd, env, timeout)
    if result.returncode != 0:
        raise RuntimeError(
            f"command exited {result.returncode}: {' '.join(argv)}\n"
            f"{text(result.stdout)}{text(result.stderr)}"
        )
    return result
def digest_bytes(data: bytes) -> str:
    """Return the evidence digest used by the report."""
    return hashlib.sha256(data).hexdigest()
def digest(path: Path) -> str:
    """Hash one immutable input or generated artifact."""
    return digest_bytes(path.read_bytes())
def commit(repo: Path, ref: str, env: dict[str, str]) -> str:
    """Resolve a commit without accepting option-shaped revisions."""
    value = text(checked(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        repo, env, 120,
    ).stdout).strip()
    if not re.fullmatch(r"[0-9a-f]{40,64}", value):
        raise ValueError(f"invalid resolved commit: {value!r}")
    return value
def export(repo: Path, revision: str, destination: Path, env: dict[str, str]) -> None:
    """Export committed source without reading the shared checkout."""
    payload = archive(repo, revision, env=env, timeout=120)
    destination.mkdir()
    extract_archive(payload, destination)
def permission(baseline: str, current: str) -> str:
    """Return the manifest boundary's Cargo-compatible change class."""
    def core(version: str) -> tuple[int, int, int]:
        match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[-+].*)?", version)
        if match is None:
            raise ValueError(f"unsupported version {version!r}")
        return tuple(map(int, match.groups()))

    old, new = core(baseline), core(current)
    if new < old:
        raise ValueError(f"version decreases: {baseline} -> {current}")
    if (new[0] > old[0] or (old[0] == 0 and new[1] > old[1])
            or (old[:2] == (0, 0) and new[2] > old[2])):
        return "major"
    if new[1] > old[1]:
        return "minor"
    # Cargo treats 0.y.z and 0.y.(z+1) as compatible, and the Cargo book's
    # SemVer guide reads "changes in z as a minor release" before 1.0: the
    # third number is the only compatible slot a 0.y crate has. So a 0.y.z
    # bump may carry minor-class changes (a deprecation, a new trait impl),
    # not only patch-class ones; without this, a pre-1.0 crate could only
    # deprecate an item by also breaking every dependent's version range.
    if old[0] == 0 and new[2] > old[2]:
        return "minor"
    return "patch"
def cargo_features(policy: str, features: list[str]) -> list[str]:
    """Map one explicit feature policy to Cargo flags."""
    flags = {"all": ["--all-features"], "default": [], "explicit": ["--no-default-features"]}[policy]
    return flags + (["--features", ",".join(features)] if features else [])
def semver_features(policy: str, features: list[str]) -> list[str]:
    """Map the same feature policy to cargo-semver-checks flags."""
    flags = {
        "all": ["--all-features"],
        "default": ["--default-features"],
        "explicit": ["--only-explicit-features"],
    }[policy]
    return flags + sum((["--features", feature] for feature in features), [])
def inventory(manifest: Path, env: dict[str, str]) -> tuple[dict[str, dict], Path]:
    """Read resolved package facts without changing the committed lock."""
    result = checked([
        "cargo", "metadata", "--locked", "--no-deps", "--format-version", "1",
        "--manifest-path", str(manifest),
    ], manifest.parent, env)
    metadata = json.loads(text(result.stdout))
    members = set(metadata["workspace_members"])
    packages = {item["name"]: item for item in metadata["packages"] if item["id"] in members}
    return packages, Path(metadata["workspace_root"]) / "Cargo.lock"

def compiled_packages(manifest: Path, package: str, env: dict[str, str],
                      config: dict) -> tuple[dict, list[dict] | None]:
    """Record Cargo packages emitted by the selected locked check."""
    flags = cargo_features(config["feature_policy"], config["features"])
    command = [
        "cargo", "check", "--locked", "--manifest-path", str(manifest),
        "--package", package, "--target", config["target"], *flags,
        "--message-format=json",
    ]
    try:
        result = invoke(command, manifest.parent, env)
    except (process_tree.ProcessTreeTimeout, process_tree.ProcessTreeCleanupError) as error:
        messages = getattr(error, "stdout", None) or b""
        diagnostics = getattr(error, "stderr", None) or str(error).encode()
        return {"command": command, "status": type(error).__name__,
                "messages_sha256": digest_bytes(messages),
                "diagnostics_sha256": digest_bytes(diagnostics),
                "evidence_error": str(error)}, None
    messages, diagnostics = result.stdout or b"", result.stderr or b""
    record = {
        "command": command,
        "exit_code": result.returncode,
        "status": "pass" if result.returncode == 0 else "execution_error",
        "messages_sha256": digest_bytes(messages),
        "diagnostics_sha256": digest_bytes(diagnostics),
    }
    if result.returncode != 0:
        record["evidence_error"] = "locked compilation failed"
        return record, None
    artifact_ids = set()
    try:
        for line in text(messages).splitlines():
            value = json.loads(line)
            if value.get("reason") == "compiler-artifact":
                package_id = value["package_id"]
                if not isinstance(package_id, str):
                    raise TypeError("compiler-artifact package_id is not a string")
                artifact_ids.add(package_id)
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        record["evidence_error"] = f"invalid Cargo message: {error}"
        return record, None
    record["compiler_artifact_package_ids"] = sorted(artifact_ids)
    metadata_command = [
        "cargo", "metadata", "--locked", "--format-version", "1",
        "--manifest-path", str(manifest), "--filter-platform", config["target"], *flags,
    ]
    try:
        metadata = json.loads(text(checked(
            metadata_command, manifest.parent, env,
        ).stdout))
        identities = {item["id"]: item for item in metadata["packages"]}
        selected = [item["id"] for item in metadata["packages"]
                    if item["name"] == package and item["id"] in metadata["workspace_members"]]
        if len(selected) != 1 or selected[0] not in artifact_ids:
            raise ValueError(f"selected package artifact is missing for {package!r}")
        record["selected_package_id"] = selected[0]
        missing = artifact_ids.difference(identities)
        if missing:
            raise ValueError(f"metadata lacks artifact identities: {sorted(missing)!r}")
    except Exception as error:
        record["evidence_error"] = str(error)
        return record, None
    return record, sorted(
        ({"id": item["id"], "name": item["name"], "version": item["version"],
          "source": item["source"]}
         for package_id in artifact_ids.difference(selected)
         for item in (identities[package_id],)),
        key=lambda item: item["id"],
    )


def native_command(checker, manifest: Path, package: str, baseline: str,
                   config: dict, release_type: str) -> list[str]:
    """Build the native discovery command; policy is evaluated separately."""
    return checker.command([
        "--manifest-path", str(manifest), "--package", package,
        "--baseline-rev", baseline, "--release-type", release_type,
        "--target", config["target"], *semver_features(config["feature_policy"], config["features"]),
    ])


def result_record(command: list[str], result) -> dict:
    """Record a reviewable command result without interpreting exit 101 as success."""
    diagnostics = text(result.stdout) + text(result.stderr)
    statuses = {0: "pass", 100: "deny_findings", 101: "execution_error"}
    return {
        "command": command,
        "exit_code": result.returncode,
        "status": statuses.get(result.returncode, "unknown_failure"),
        "diagnostics": diagnostics,
        "diagnostics_sha256": digest_bytes(diagnostics.encode()),
    }


def attempt(command: list[str], cwd: Path, env: dict[str, str],
            timeout: float = COMMAND_SECONDS, checker=None) -> dict:
    """Classify execution and cleanup failures without fabricating a verdict."""
    if checker is not None:
        checker.verify()
    try:
        return result_record(command, invoke(command, cwd, env, timeout))
    except process_tree.ProcessTreeTimeout as error:
        diagnostics = text(error.stdout) + text(error.stderr)
        return {"command": command, "exit_code": None, "status": "timeout",
                "diagnostics": diagnostics,
                "diagnostics_sha256": digest_bytes(diagnostics.encode())}
    except process_tree.ProcessTreeCleanupError as error:
        diagnostics = str(error)
        return {"command": command, "exit_code": None, "status": "cleanup_error",
                "diagnostics": diagnostics,
                "diagnostics_sha256": digest_bytes(diagnostics.encode())}
    finally:
        if checker is not None:
            checker.verify()


def evaluation(native: dict, severity_check: dict | None, baseline: str, current: str,
               phase: str, declared_impact: str) -> tuple[dict, int]:
    """Separate API discovery, manifest admissibility, and the gate verdict."""
    ranks = {"patch": 0, "minor": 1, "major": 2}
    try:
        boundary = permission(baseline, current)
    except ValueError as error:
        manifest = {"status": "inadmissible", "boundary": None, "reason": str(error)}
    else:
        if phase == "development":
            manifest = {
                "status": "not_required", "boundary": boundary,
                "reason": "development analysis does not require a release version boundary",
            }
        elif ranks[boundary] >= ranks[declared_impact]:
            manifest = {
                "status": "admissible", "boundary": boundary,
                "reason": "manifest boundary permits the declared release impact",
            }
        else:
            manifest = {
                "status": "inadmissible", "boundary": boundary,
                "reason": "declared release impact exceeds the manifest boundary",
            }
    if native["exit_code"] == 0:
        required_impact, compatibility = "patch", "compatible"
    elif native["exit_code"] == 100 and severity_check is not None:
        if severity_check["exit_code"] == 0:
            required_impact, compatibility = "minor", "compatible"
        elif severity_check["exit_code"] == 100:
            required_impact, compatibility = "major", "breaking"
        else:
            required_impact, compatibility = None, "unverified"
    else:
        required_impact, compatibility = None, "unverified"
    if compatibility == "unverified":
        verdict, reason, exit_code = (
            "unverified", "native severity classification did not complete", 101,
        )
    elif manifest["status"] == "inadmissible":
        verdict, reason, exit_code = "deny", manifest["reason"], 101
    elif ranks[declared_impact] < ranks[required_impact]:
        verdict, reason, exit_code = (
            "deny", "native required impact exceeds the declared impact", 100,
        )
    elif compatibility == "breaking" and phase == "development":
        verdict, reason, exit_code = (
            "deny", "breaking development analysis requires reviewed admission", 100,
        )
    elif compatibility == "breaking":
        verdict, reason, exit_code = (
            "pass", "declared major release has a major manifest boundary", 0,
        )
    else:
        verdict, reason, exit_code = (
            "pass", "declared impact covers the native required impact", 0,
        )
    return {
        "declared_impact": declared_impact,
        "required_impact": required_impact,
        "native_compatibility": compatibility,
        "manifest_release_admissibility": manifest,
        "gate_verdict": verdict,
        "gate_reason": reason,
    }, exit_code


def supplemental(roots: list[Path], manifests: list[Path], locks: list[Path],
                 package: str, env: dict[str, str], config: dict) -> dict:
    """Collect locked consumer evidence without claiming API compatibility."""
    before = [digest(lock) for lock in locks]
    checks, dependencies = [], []
    for root, manifest in zip(roots, manifests):
        # Both sides build into one target and a same-named path package shares
        # a unit across them, so a side exported before the other's build reads
        # as older than that build's output. Stamp each side as it is built.
        restamp_tree(root)
        check, compiled = compiled_packages(manifest, package, env, config)
        checks.append(check)
        dependencies.append(compiled)
    if before != [digest(lock) for lock in locks]:
        raise RuntimeError(f"Cargo.lock changed while checking {package}")
    available = all(compiled is not None for compiled in dependencies)
    return {
        "kind": "SUPPLEMENTAL",
        "disposition": "requires-review" if available else "failed",
        "api_comparison": "unsupported",
        "consumer_contract": {
            "compilation": checks,
            "cargo_package_coverage": "compiler-artifact" if available else "unsupported",
            "compiled_dependencies": dependencies,
        },
        "baseline_lock_sha256": before[0],
        "current_lock_sha256": before[1],
    }


def compare(args, checker=None) -> int:
    """Attempt every native baseline and write evidence even when one is unavailable."""
    if checker is None:
        with prepared_checker() as owned:
            return compare(args, owned)
    repo = args.repo.resolve()
    env = dict(os.environ, RUSTUP_TOOLCHAIN=args.toolchain)
    target_dir = Path(env.get("CARGO_TARGET_DIR", "")).resolve()
    if not env.get("CARGO_TARGET_DIR"):
        raise ValueError("CARGO_TARGET_DIR must name the shared build cache")
    env["CARGO_TARGET_DIR"] = str(target_dir)
    base, head = commit(repo, args.base, env), commit(repo, args.head, env)
    if commit(repo, "HEAD", env) != head:
        raise ValueError("--head must be the checked-out revision used by the native tool")
    if invoke(["git", "diff-index", "--quiet", head, "--"], repo, env, 120).returncode != 0:
        raise ValueError("native comparison requires a clean tracked checkout")
    phase = getattr(args, "phase", "release")
    config = {
        "phase": phase,
        "change_class": args.change_class,
        "native_discovery_impact": "patch",
        "feature_policy": args.feature_policy,
        "features": args.features,
        "target": args.target,
        "toolchain": args.toolchain,
    }
    report = {
        "schema": 2, "base": base, "head": head, "configuration": config,
        "tool": checker.provenance, "packages": [],
    }
    exit_code = 0
    args.report.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="atlas-semver-") as directory:
            workspace = Path(directory)
            roots = [workspace / "baseline", workspace / "current"]
            for revision, root in zip((base, head), roots):
                export(repo, revision, root, env)
            relative = Path(args.manifest_path)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("manifest path must stay inside the committed snapshot")
            manifests = [root / relative for root in roots]
            inventories, locks = zip(*(inventory(manifest, env) for manifest in manifests))
            for package in args.packages:
                pair = [inventory_[package] for inventory_ in inventories]
                command = native_command(checker, repo / relative, package, base, config, "patch")
                native = attempt(command, repo, env, checker=checker)
                severity_check = None
                if native["exit_code"] == 100:
                    severity_check = attempt(
                        native_command(checker, repo / relative, package, base, config, "minor"),
                        repo, env, checker=checker,
                    )
                entry = {
                    "name": package, "versions": [pair[0]["version"], pair[1]["version"]],
                    "native": native,
                    "manifest_sha256": [digest(manifest) for manifest in manifests],
                    "lock_sha256": [digest(lock) for lock in locks],
                }
                if severity_check is not None:
                    entry["severity_check"] = severity_check
                outcome, package_exit = evaluation(
                    native, severity_check, pair[0]["version"], pair[1]["version"],
                    phase, args.change_class,
                )
                entry.update(outcome)
                exit_code = max(exit_code, package_exit)
                if native["exit_code"] not in (0, 100):
                    known = native["exit_code"] == 101 and all(
                        fragment in native["diagnostics"]
                        for fragment in KNOWN_RESOLUTION_DIAGNOSTICS
                    )
                    entry["known_resolution_limitation"] = known
                    if known:
                        try:
                            entry["supplemental"] = supplemental(
                                roots, manifests, list(locks), package, env, config,
                            )
                        except Exception as error:
                            entry["supplemental"] = {
                                "kind": "SUPPLEMENTAL", "disposition": "failed",
                                "error": f"{type(error).__name__}: {error}",
                            }
                report["packages"].append(entry)
    finally:
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return exit_code


def parse_args(argv: list[str] | None = None):
    """Parse the explicit comparison contract."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--manifest-path", default="Cargo.toml")
    parser.add_argument("--package", required=True)
    parser.add_argument("--toolchain", required=True)
    parser.add_argument("--phase", choices=("development", "release"), default="release")
    parser.add_argument("--change-class", choices=("patch", "minor", "major"), required=True)
    parser.add_argument("--feature-policy", choices=("all", "default", "explicit"), required=True)
    parser.add_argument("--features", default="")
    parser.add_argument("--target", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    args.packages = [name.strip() for name in args.package.split(",") if name.strip()]
    args.features = [name.strip() for name in args.features.split(",") if name.strip()]
    if not args.packages or len(args.packages) != len(set(args.packages)):
        parser.error("--package must contain unique names")
    if args.feature_policy != "explicit" and args.features:
        parser.error("--features requires --feature-policy explicit")
    return args


def main() -> int:
    """Run the comparison contract."""
    return compare(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
