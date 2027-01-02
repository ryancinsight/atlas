#!/usr/bin/env python3
"""Rehearse one trusted local Cargo archive against an independent test inventory.

This executes the package and its dependencies. Only run reviewed local inputs.
The report identifies a local test run and grants no release or receipt status.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

from atlas_git_process import clean_process_env, unpack_archive
from atlas_release_archive import MAX_ARCHIVE, archive_payload
from atlas_release_checkout import fresh_outputs
from atlas_release_provider import identity
from atlas_release_receipt import read_bounded
import process_tree


def run_cargo(root, env, args, timeout):
    result = process_tree.run(["cargo", *args], cwd=root, env=env, timeout=timeout,
                              stdout_limit=8 * 1024 * 1024, stderr_limit=8 * 1024 * 1024)
    output = result.stdout.decode("utf-8", errors="replace")
    if result.returncode:
        raise ValueError(f"cargo exited {result.returncode}\n"
                         + result.stderr.decode("utf-8", errors="replace") + output)
    return output


def passed_tests(output: str, expected: list[str]) -> list[str]:
    """Require one standard libtest run, with no failures or filtered cases."""
    lines = output.splitlines()
    passed = sorted(line.removeprefix("test ").removesuffix(" ... ok") for line in lines
                    if line.startswith("test ") and line.endswith(" ... ok"))
    summaries = [line for line in lines if line.startswith("test result:")]
    summary = (f"test result: ok. {len(expected)} passed; 0 failed; 0 ignored; "
               "0 measured; 0 filtered out;")
    if passed != sorted(expected) or len(summaries) != 1 or not summaries[0].startswith(summary):
        raise ValueError(f"test inventory mismatch: expected {sorted(expected)}, "
                         f"passed {passed}, summaries {summaries}")
    return passed


def rehearse(args):
    if not identity.NAME.fullmatch(args.package) or not identity.VERSION.fullmatch(args.version):
        raise ValueError("invalid package name or version")
    if not re.fullmatch("[0-9a-f]{40}", args.revision):
        raise ValueError("expected a full lowercase Git revision")
    if not identity.NAME.fullmatch(args.test):
        raise ValueError("invalid integration test target")
    if len(set(args.expect)) != len(args.expect) or not all(args.expect):
        raise ValueError("expected inventory must contain distinct nonempty test names")

    data = read_bounded(args.archive, MAX_ARCHIVE)
    archive_payload(data, args.package, args.version, args.revision, args.package_path)
    # Use the exact bytes we inspected, never reopen a mutable archive path.
    with tempfile.TemporaryDirectory(prefix="atlas-archive-") as directory:
        parent = Path(directory).resolve()
        unpack_archive(data, parent)
        root = parent / f"{args.package}-{args.version}"
        with fresh_outputs(root) as (env, target, _):
            env = clean_process_env(env)
            command = ["test", "--locked", "--target-dir", str(target), "--test", args.test]
            run_cargo(root, env, [*command, "--no-run"], timeout=600)
            output = run_cargo(root, env, [*command, "--", "--color=never", "--format=pretty",
                                          "--test-threads=1"], timeout=60)
            passed = passed_tests(output, args.expect)
    return {"package": args.package, "version": args.version, "revision": args.revision,
            "package_path": args.package_path, "sha256": hashlib.sha256(data).hexdigest(),
            "target": args.test, "passed": passed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--package", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--package-path", default="", help="package directory relative to the Git root")
    parser.add_argument("--test", required=True, help="one standard Cargo integration-test target")
    parser.add_argument("--expect", nargs="+", required=True, help="all expected qualified test names")
    try:
        print(json.dumps(rehearse(parser.parse_args()), sort_keys=True))
    except (OSError, RuntimeError, ValueError, tarfile.TarError, EOFError,
            subprocess.TimeoutExpired) as error:
        print(f"archive rehearsal failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
