"""Run the local archive command against real same-version Cargo packages."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from atlas_git_process import clean_process_env

SCRIPT = Path(__file__).resolve().parents[1] / "atlas_archive_tests.py"


@pytest.fixture(scope="module")
def revisions(tmp_path_factory):
    root = tmp_path_factory.mktemp("same-version")
    repo = root / "package"
    repo.mkdir()
    env = dict(clean_process_env(), CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(root / "shared"),
               CARGO_BUILD_BUILD_DIR=str(root / "build"))

    def execute(*args):
        return subprocess.run(args, cwd=repo, env=env, capture_output=True, text=True,
                              timeout=60, check=True).stdout.strip()

    execute("git", "init", "-q")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "Cargo.toml").write_text('[package]\nname="area-check"\nversion="1.0.0"\nedition="2021"\n')
    (repo / "src/lib.rs").write_text("pub fn twice_area(x: i32, y: i32) -> i32 { x * y }\n")
    execute("cargo", "generate-lockfile")
    cases = []
    tests = repo / "tests/geometry.rs"
    for name, statement in [
        ("positive", "assert_eq!(area_check::twice_area(3, 4), 12)"),
        ("negative", "assert_eq!(area_check::twice_area(-5, 2), -10)"),
        ("wrong", "assert_eq!(area_check::twice_area(2, 3), 7)"),
    ]:
        with tests.open("a") as stream:
            stream.write(f"#[test] fn {name}() {{ {statement}; }}\n")
        if name == "positive":
            (repo / "tests/partial.rs").write_text(
                "#[test] fn active() { assert_eq!(area_check::twice_area(4, 2), 8); }\n"
                "#[test] #[ignore] fn deferred() { assert_eq!(area_check::twice_area(1, 7), 7); }\n"
            )
        execute("git", "add", "src", "tests", "Cargo.toml", "Cargo.lock")
        execute("git", "-c", "user.name=Atlas", "-c", "user.email=tests@example.invalid",
                "commit", "--no-gpg-sign", "-qm", name)
        execute("cargo", "package", "--locked", "--no-verify")
        archive = root / f"{name}.crate"
        (root / "shared/package/area-check-1.0.0.crate").replace(archive)
        cases.append((archive, execute("git", "rev-parse", "HEAD")))
    # A rehearsal must not write into either inherited directory.
    for key in ("CARGO_TARGET_DIR", "CARGO_BUILD_BUILD_DIR"):
        env[key] += "-unrelated"
    return root, env, cases


def verify(revisions, index, *expected, revision=None, target="geometry"):
    root, env, cases = revisions
    archive, commit = cases[index]
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(archive), "--package", "area-check",
         "--version", "1.0.0", "--revision", revision or commit, "--test", target,
         "--expect", *expected], cwd=root, env=env, capture_output=True, text=True, timeout=60)
    assert not Path(env["CARGO_TARGET_DIR"]).exists()
    assert not Path(env["CARGO_BUILD_BUILD_DIR"]).exists()
    return result


def test_distinct_archives_run_their_own_inventory(revisions):
    for index, expected in enumerate([["positive"], ["negative", "positive"]]):
        result = verify(revisions, index, *expected)
        assert result.returncode == 0, result.stderr
        archive, revision = revisions[2][index]
        report = json.loads(result.stdout)
        assert report["passed"] == expected
        assert report["revision"] == revision
        assert report["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()


def test_reject_wrong_revision(revisions):
    result = verify(revisions, 0, "positive", revision=revisions[2][1][1])
    assert result.returncode != 0 and "source mismatch" in result.stderr


@pytest.mark.parametrize("index, expected", [(0, ["negative", "positive"]), (1, ["positive"]),
                                              (0, ["different"]), (0, ["positive", "positive"])])
def test_exact_inventory(revisions, index, expected):
    result = verify(revisions, index, *expected)
    assert result.returncode != 0 and "inventory" in result.stderr


def test_failing_case_cannot_pass_by_name(revisions):
    result = verify(revisions, 2, "negative", "positive", "wrong")
    assert result.returncode != 0 and "wrong" in result.stderr


def test_ignored_case_is_not_a_complete_run(revisions):
    result = verify(revisions, 0, "active", target="partial")
    assert result.returncode != 0 and "1 ignored" in result.stderr
