#!/usr/bin/env python3
"""Report duplicate crate versions pinned in a Cargo.lock file.

A "duplicate" is one crate name with two or more pinned versions. Repeated
dependencies bloat builds, split the dependency graph, and hide stale pins
behind a workspace that looks unified. This script is the tracking half of
the atlas duplicate-crate policy: run it against member lockfiles, unify
what it reports, and re-run to confirm the rows are gone.

Usage:
    python atlas-lock-duplicates.py path/to/Cargo.lock [--json]

Exit status is 0 when no duplicates are found and 1 when any are, so CI can
gate on it. Human output is a plain table; --json emits machine-readable
rows for dashboards and follow-up automation.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class DuplicateRow:
    """One crate name pinned at more than one version."""

    name: str
    versions: tuple[str, ...]


_PACKAGE_RE = re.compile(
    r"\[\[package\]\]\s*\nname = \"([^\"]+)\"\s*\nversion = \"([^\"]+)\"",
)


def parse_lockfile(text: str) -> dict[str, set[str]]:
    """Map each crate name in a Cargo.lock to its pinned versions."""
    pinned: dict[str, set[str]] = {}
    for match in _PACKAGE_RE.finditer(text):
        pinned.setdefault(match.group(1), set()).add(match.group(2))
    return pinned


def find_duplicates(pinned: dict[str, set[str]]) -> list[DuplicateRow]:
    """Return one row per crate with more than one pinned version, sorted."""
    rows = [
        DuplicateRow(name=name, versions=tuple(sorted(versions)))
        for name, versions in pinned.items()
        if len(versions) > 1
    ]
    return sorted(rows, key=lambda row: row.name)


def render_text(rows: list[DuplicateRow]) -> str:
    """Render rows as a plain table (empty string when clean)."""
    if not rows:
        return "no duplicate crate versions"
    width = max(len(row.name) for row in rows)
    lines = [
        f"{row.name:<{width}}  {', '.join(row.versions)}" for row in rows
    ]
    header = f"{len(rows)} duplicate crate(s)"
    return "\n".join([header, *lines])


def render_json(rows: list[DuplicateRow]) -> str:
    """Render rows as JSON for automation."""
    payload = [{"name": row.name, "versions": list(row.versions)} for row in rows]
    return json.dumps({"duplicates": payload}, indent=2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lockfile", help="path to a Cargo.lock file")
    parser.add_argument("--json", action="store_true", help="emit JSON rows")
    args = parser.parse_args(argv)
    with open(args.lockfile, encoding="utf-8") as handle:
        pinned = parse_lockfile(handle.read())
    rows = find_duplicates(pinned)
    print(render_json(rows) if args.json else render_text(rows))
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
