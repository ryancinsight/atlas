"""Run only real, offline Git/Cargo receipt fixtures on a hosted native runner."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import process_tree

TOOLCHAIN = "1.97.0"
PLATFORMS = {"Linux": "linux", "macOS": "darwin", "Windows": "win32"}
MIN_TESTS = 6
SUITE_DEADLINE_SECONDS = 300


def require_suite(suite):
    count = suite.countTestCases()
    if count < MIN_TESTS:
        raise SystemExit(f"incomplete native receipt fixture suite: {count}")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or result.testsRun != count:
        raise SystemExit("native publication receipt qualification incomplete")


def exercise_fixtures():
    if sys.platform != PLATFORMS[os.environ["RUNNER_OS"]]:
        raise SystemExit(f"expected native runner Python, got {sys.platform}")
    workspace = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    parent = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if workspace.is_relative_to(parent) or parent.is_relative_to(workspace):
        raise SystemExit("receipt fixture parent must be external to workspace")
    if os.environ.get("CARGO_NET_OFFLINE") != "true" or os.environ.get("RUSTUP_TOOLCHAIN") != TOOLCHAIN:
        raise SystemExit("expected explicit offline fixture and native Rust toolchain")
    subprocess.run(["git", "--version"], check=True)
    for command in ("cargo", "rustc"):
        version = subprocess.check_output([command, f"+{TOOLCHAIN}", "--version"], cwd=parent)
        if not version.startswith(f"{command} {TOOLCHAIN} ".encode()):
            raise SystemExit("unexpected native fixture toolchain")
    with tempfile.TemporaryDirectory(prefix="atlas-receipt-native-", dir=parent) as directory:
        for name in ("TMPDIR", "TEMP", "TMP"):
            os.environ[name] = directory
        tempfile.tempdir = None
        if Path(tempfile.gettempdir()).resolve() != Path(directory).resolve():
            raise SystemExit("receipt fixtures are not using the dedicated external directory")
        suite = unittest.defaultTestLoader.discover(
            str(workspace / "scripts/native_tests"), pattern="test_atlas_release_checkout.py")
        require_suite(suite)


def main():
    # An enclosing, shared process-tree deadline covers discovery, every
    # subprocess and cleanup, rather than adding per-fixture timeouts.
    if sys.argv[1:] == ["--fixtures"]:
        exercise_fixtures()
        return
    if sys.argv[1:]:
        raise SystemExit("unexpected qualification arguments")
    result = process_tree.run([sys.executable, "-B", str(Path(__file__).resolve()), "--fixtures"],
                              timeout=SUITE_DEADLINE_SECONDS,
                              output_mode=process_tree.OutputMode.INHERIT)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
