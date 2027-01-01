"""Create a comparison archive at a verified exact checkout, without builds."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import tempfile
import tomllib

from atlas_git_process import execute, clean_process_env
import process_tree
from atlas_release_archive import MAX_ARCHIVE, MAX_METADATA, _strict_json
from atlas_release_receipt import MAX_LEDGER, Receipt, read_bounded, select_receipt, verify_reuse
from atlas_release_provider import strict
from atlas_release_admission import reverify_admission


def git_bytes(checkout, *args, limit=16 * 1024 * 1024):
    result = process_tree.run(["git", "--no-replace-objects", "-C", str(checkout), *args],
                              env={**clean_process_env(), "GIT_NO_LAZY_FETCH": "1"}, timeout=30,
                              stdout_limit=limit, stderr_limit=64 * 1024)
    if result.returncode:
        raise ValueError("cannot establish checkout identity: " + " ".join(args))
    return result.stdout or b""


def git_output(checkout, *args):
    return git_bytes(checkout, *args).decode().strip()


def ensure_checkout(checkout: Path, repository: str, current: str):
    # A receipt's ancestry is meaningful only without hidden Git grafts.
    if any(key in os.environ for key in ("GIT_GRAFT_FILE", "GIT_SHALLOW_FILE")) or os.path.lexists(
            checkout / ".git/info/grafts"):
        raise ValueError("receipt checkout uses a redirected Git history")
    strict.strict_checkout(checkout, current, required=("Cargo.toml", "Cargo.lock"))
    expected = {f"https://github.com/{repository}.git", f"https://github.com/{repository}",
                f"git@github.com:{repository}.git", f"git@github.com:{repository}"}
    if git_output(checkout, "remote", "get-url", "origin").casefold() not in {
            url.casefold() for url in expected}:
        raise ValueError("candidate repository remote mismatch")


def regular_blob(checkout, revision, relative, *, required=True):
    strict.validate_portable_paths([relative])
    tree = git_bytes(checkout, "--literal-pathspecs", "ls-tree", "--full-tree", "-z",
                     revision, "--", relative, limit=MAX_LEDGER)
    if not tree and not required:
        return None
    rows = tree.split(b"\0")
    if len(rows) != 2 or rows[1]:
        raise ValueError("expected one regular committed package source")
    metadata, separator, name = rows[0].partition(b"\t")
    fields = metadata.split()
    if (separator != b"\t" or name != relative.encode("utf-8") or len(fields) != 3
            or fields[0] not in (b"100644", b"100755") or fields[1] != b"blob"
            or not re.fullmatch(rb"[0-9a-f]{40}", fields[2])):
        raise ValueError("expected a regular committed package source")
    return fields[2].decode("ascii")


def blob_data(checkout, object_id, limit):
    size = int(git_output(checkout, "cat-file", "-s", object_id))
    if size > limit:
        raise ValueError("committed package metadata exceeds budget")
    data = git_bytes(checkout, "cat-file", "blob", object_id, limit=limit)
    if len(data) != size:
        raise ValueError("committed package blob size mismatch")
    return data


def inherited_sources(checkout, revision, package_path, manifest):
    workspace = None
    flattened = {}
    for key in ("readme", "license-file"):
        value = manifest["package"].get(key)
        parent = package_path
        if isinstance(value, dict) and value == {"workspace": True}:
            if workspace is None:
                oid = regular_blob(checkout, revision, "Cargo.toml")
                workspace = tomllib.loads(blob_data(checkout, oid, MAX_METADATA).decode())
            value = workspace["workspace"]["package"].get(key)
            parent = ""
        if not isinstance(value, str):
            continue
        if PurePosixPath(value).is_absolute():
            raise ValueError("absolute inherited package source")
        relative = posixpath.normpath(posixpath.join(parent, value))
        strict.validate_portable_paths([relative])
        flattened.setdefault(PurePosixPath(relative).name, set()).add(relative)
    return flattened


def verify_package_sources(checkout, revision, package_path, payload):
    """Bind every non-generated payload to its historical regular Git blob."""
    if package_path:
        strict.validate_portable_paths([package_path])
    manifest_path = posixpath.join(package_path, "Cargo.toml")
    oid = regular_blob(checkout, revision, manifest_path)
    if payload["Cargo.toml.orig"].git_blob != oid:
        raise ValueError("packaged original manifest differs from committed source")
    manifest = tomllib.loads(blob_data(checkout, oid, MAX_METADATA).decode())
    flattened = inherited_sources(checkout, revision, package_path, manifest)
    for name, file in payload.items():
        if name in ("Cargo.toml", "Cargo.toml.orig", "Cargo.lock"):
            continue
        direct = posixpath.join(package_path, name)
        oid = regular_blob(checkout, revision, direct, required=False)
        if oid is None:
            candidates = flattened.get(name, set())
            if len(candidates) != 1:
                raise ValueError("archive member is not a uniquely committed package source")
            oid = regular_blob(checkout, revision, next(iter(candidates)))
        if oid != file.git_blob:
            raise ValueError("archive member differs from committed package source")


def cargo_output(args, checkout, env, *, timeout=60, limit=MAX_LEDGER):
    result = process_tree.run(args, cwd=checkout, env=env, timeout=timeout,
                              stdout_limit=limit, stderr_limit=MAX_LEDGER)
    if result.returncode:
        raise ValueError("exact receipt Cargo operation failed")
    return result.stdout or b""


@contextmanager
def fresh_outputs(checkout):
    """Use one private output pair; preserve the caller's dependency cache."""
    with tempfile.TemporaryDirectory(prefix="atlas-receipt-", dir=checkout.parent) as temporary:
        parent = strict.external_directory(checkout, Path(temporary).resolve())
        settings = {"CARGO_TARGET_DIR": str(parent / "target"),
                    "CARGO_BUILD_BUILD_DIR": str(parent / "build")}
        previous = {key: os.environ.get(key) for key in settings}
        try:
            os.environ.update(settings)
            for key, value in settings.items():
                Path(value).mkdir()
                strict.external_target(checkout, Path(value), setting=key)
            yield dict(os.environ), Path(settings["CARGO_TARGET_DIR"]), Path(settings["CARGO_BUILD_BUILD_DIR"])
            for key, value in settings.items():
                strict.bound_target(checkout, Path(value), setting=key)
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def package_checkout(checkout: Path, receipt: Receipt, current: str):
    """Package anew with exact toolchain, standalone outputs and source inputs."""
    receipt.validate()
    ensure_checkout(checkout, receipt.repository, current)
    fingerprint = hashlib.sha256()
    for program in ("rustc", "cargo"):
        version = cargo_output([program, f"+{receipt.toolchain}", "--version", "--verbose"],
                               checkout, dict(os.environ), timeout=30).rstrip(b"\r\n")
        if not version.startswith(f"{program} {receipt.toolchain} ".encode()):
            raise ValueError("package toolchain does not match the receipt")
        fingerprint.update(version.replace(b"\r\n", b"\n") + b"\n")
    if fingerprint.hexdigest() != receipt.toolchain_identity:
        raise ValueError("actual Rust/Cargo identity differs from qualifying toolchain")
    with fresh_outputs(checkout) as (env, target, build):
        metadata = _strict_json(cargo_output(
            ["cargo", f"+{receipt.toolchain}", "metadata", "--locked", "--no-deps", "--format-version", "1"],
            checkout, env))
        if any(Path(metadata[field]).resolve() != expected for field, expected in
               (("workspace_root", checkout), ("target_directory", target), ("build_directory", build))):
            raise ValueError("Cargo metadata differs from exact workspace or output roots")
        matches = [p for p in metadata["packages"] if p["name"] == receipt.name and p["version"] == receipt.version
                   and p["id"] in metadata["workspace_members"] and p["source"] is None]
        if len(matches) != 1 or (matches[0]["publish"] is not None and "crates-io" not in matches[0]["publish"]):
            raise ValueError("candidate package is not an exact publishable workspace member")
        manifest = Path(matches[0]["manifest_path"])
        if manifest.resolve(strict=True) != manifest or manifest.name != "Cargo.toml":
            raise ValueError("candidate manifest is not an exact committed package path")
        relative = manifest.relative_to(checkout).as_posix()
        regular_blob(checkout, current, relative)
        package_path = manifest.parent.relative_to(checkout).as_posix()
        path = "" if package_path == "." else package_path
        cargo_output(["cargo", f"+{receipt.toolchain}", "package", "--locked", "--no-verify", "--registry", "crates-io",
                      "--target-dir", str(target), "-p", f"{receipt.name}@{receipt.version}"],
                     checkout, env, timeout=300)
        archive = target / "package" / f"{receipt.name}-{receipt.version}.crate"
        info = archive.lstat()
        if (archive.resolve(strict=True) != archive or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
            raise ValueError("package output is not an independent regular archive")
        data = read_bounded(archive, MAX_ARCHIVE)
    ensure_checkout(checkout, receipt.repository, current)
    return data, path


def verify_checkout(receipt, current, checkout, **options):
    ensure_checkout(checkout, receipt.repository, current)
    reverify_admission(receipt)
    def ancestor(source, target):
        return execute(checkout, ("--no-replace-objects", "merge-base", "--is-ancestor", source, target),
                       env={**clean_process_env(), "GIT_NO_LAZY_FETCH": "1"}, timeout=30).returncode == 0

    def source_matches(revision, path, payload):
        verify_package_sources(checkout, revision, path, payload)

    data, path = package_checkout(checkout, receipt, current)
    return verify_reuse(receipt, current, data, path, ancestor, source_matches, **options)


def committed_data(checkout: Path, path: Path, current: str) -> bytes:
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("expected a repository-relative receipt ledger or policy")
    oid = regular_blob(checkout, current, path.as_posix())
    return blob_data(checkout, oid, MAX_LEDGER)


def committed_ledger(checkout: Path, path: Path, repository: str, current: str) -> bytes:
    """Only a regular, tracked file from this exact checkout is admissible."""
    ensure_checkout(checkout, repository, current)
    return committed_data(checkout, path, current)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--package", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--current", required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    ensure_checkout(root, args.repository, args.current)
    receipt = select_receipt(committed_data(root, args.ledger, args.current),
                             args.repository, args.package, args.version)
    verify_checkout(receipt, args.current, root)
    print(f"Verified {receipt.name}@{receipt.version} at {receipt.source}: {receipt.checksum}")


if __name__ == "__main__":
    main()
