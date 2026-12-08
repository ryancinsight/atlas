"""The root ignore rules hide generated state without hiding nested sources.

The pytest, ruff, and uv caches write their own `.gitignore`. That marker is
itself generated state: after a manual clean the cache tree shows as untracked
again unless the root rules cover it. The same root file must not hide a nested
`package.json` or `_`-prefixed source, which belong to a tool or a member.

The rules are exercised in a throwaway repository carrying only the root
`.gitignore`, so the result cannot come from a tool's marker or the index.
"""

from __future__ import annotations

import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def ignored(root: pathlib.Path, path: str) -> bool:
    """Whether the root rules ignore ``path``, judged without the index."""
    return (
        subprocess.run(
            ("git", "check-ignore", "--no-index", "--quiet", "--", path),
            cwd=root,
            check=False,
        ).returncode
        == 0
    )


@pytest.fixture
def root_rules(tmp_path: pathlib.Path) -> pathlib.Path:
    (tmp_path / ".gitignore").write_text(
        (ROOT / ".gitignore").read_text(encoding="utf-8"), encoding="utf-8"
    )
    subprocess.run(("git", "init", "--quiet", str(tmp_path)), check=True)
    return tmp_path


@pytest.mark.parametrize(
    "path",
    [
        ".pytest_cache/v/cache/nodeids",
        ".ruff_cache/0.15.20/data",
        ".uv-cache/interpreter-v4/entry",
        "scripts/.pytest_cache/v/cache/nodeids",
    ],
)
def test_a_root_tool_cache_is_ignored_without_the_tools_marker(
    root_rules: pathlib.Path, path: str
) -> None:
    assert ignored(root_rules, path)


@pytest.mark.parametrize("path", ["package.json", "package-lock.json", "_session.txt"])
def test_a_root_generated_file_is_ignored(root_rules: pathlib.Path, path: str) -> None:
    assert ignored(root_rules, path)


@pytest.mark.parametrize(
    "path",
    [
        "scripts/package.json",
        "scripts/_new_helper.py",
        "tools/_new/config.toml",
        "tools/_template/_new.sh",
    ],
)
def test_a_nested_source_or_config_is_not_hidden(root_rules: pathlib.Path, path: str) -> None:
    assert not ignored(root_rules, path)
