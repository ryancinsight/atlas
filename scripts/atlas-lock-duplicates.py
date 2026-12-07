#!/usr/bin/env python3
"""Report crate names with multiple pinned versions.

Usage:
    python atlas-lock-duplicates.py path/to/Cargo.lock [--json]
    python atlas-lock-duplicates.py --stack [--atlas-root PATH] [--json]
                                    [--fail-on-duplicates]

Single-lock mode exits 1 when it finds duplicates. Stack mode compares the
registered member worktrees' root locks and reports missing locks. Findings
in stack mode exit 0 unless --fail-on-duplicates is given, which exits 2.
Both modes exit 1 for unreadable or malformed input.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict, cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_stack import ROOT, registered_member_names
from lockfile import locked_package_records


@dataclass(frozen=True)
class DuplicateRow:
    """One crate name pinned at more than one version."""

    name: str
    versions: tuple[str, ...]


class PinUsage(TypedDict):
    version: str
    source: str | None
    members: list[str]


class StackDuplicate(TypedDict):
    name: str
    pins: list[PinUsage]


class StackAudit(TypedDict):
    members_audited: list[str]
    members_skipped: list[str]
    errors: list[str]
    duplicates: list[StackDuplicate]


def _package_identities(text: str) -> Iterator[tuple[str, str, str | None]]:
    for package in locked_package_records(text):
        yield (
            cast(str, package["name"]),
            cast(str, package["version"]),
            cast(str | None, package.get("source")),
        )


def parse_lockfile(text: str) -> dict[str, set[str]]:
    """Map each crate name in a Cargo.lock to its pinned versions."""
    pinned: dict[str, set[str]] = {}
    for name, version, _ in _package_identities(text):
        pinned.setdefault(name, set()).add(version)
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
    """Render rows as a plain table."""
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


def audit_stack(root: Path) -> StackAudit:
    """Scan registered worktree locks in order, retaining pin provenance."""
    result: StackAudit = {
        "members_audited": [],
        "members_skipped": [],
        "errors": [],
        "duplicates": [],
    }
    try:
        members = sorted(registered_member_names(root))
    except OSError as error:
        result["errors"].append(f"{root / '.gitmodules'}: {error}")
        return result
    member_bits = [(member, 1 << index) for index, member in enumerate(members)]
    # One integer per distinct pin tracks its registered members.
    usage: dict[str, dict[tuple[str, str | None], int]] = {}
    for member, bit in member_bits:
        lock = root / "repos" / member / "Cargo.lock"
        try:
            for name, version, source in _package_identities(lock.read_text(encoding="utf-8")):
                pins = usage.get(name)
                if pins is None:
                    pins = usage[name] = {}
                pin = (version, source)
                pins[pin] = pins.get(pin, 0) | bit
        except FileNotFoundError:
            result["members_skipped"].append(member)
        except (OSError, ValueError) as error:
            result["errors"].append(f"{member}: {error}")
        else:
            result["members_audited"].append(member)

    if not result["members_audited"] and not result["errors"]:
        result["errors"].append(f"{root}: no registered root Cargo.lock files could be audited")
    for name, pins in sorted(usage.items()):
        if len(pins) < 2 or len({version for version, _ in pins}) < 2:
            continue
        rows: list[PinUsage] = []
        ordered_pins = sorted(pins, key=lambda pin: (pin[0], pin[1] or ""))
        for version, source in ordered_pins:
            bits = pins[version, source]
            rows.append({
                "version": version,
                "source": source,
                "members": [member for member, bit in member_bits if bits & bit],
            })
        result["duplicates"].append({"name": name, "pins": rows})
    return result


def render_stack(result: StackAudit) -> str:
    audited = result["members_audited"]
    lines = [f"members audited: {len(audited)} ({', '.join(audited) or 'none'})"]
    if result["members_skipped"]:
        skipped = ", ".join(result["members_skipped"])
        lines.append(f"members skipped (no root Cargo.lock): {skipped}")
    lines.extend(f"error: {error}" for error in result["errors"])
    rows = result["duplicates"]
    lines.append(f"{len(rows)} duplicate crate(s)" if rows else "no duplicate crate versions")
    for row in rows:
        lines.append(f"{row['name']}:")
        for pin in row["pins"]:
            source = pin["source"] or "<workspace>"
            lines.append(f"  {pin['version']} [{source}] <- {', '.join(pin['members'])}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lockfile", nargs="?", type=Path, help="path to a Cargo.lock file")
    parser.add_argument("--stack", action="store_true", help="compare registered members' root locks")
    parser.add_argument("--atlas-root", type=Path, help="Atlas checkout to scan in stack mode")
    parser.add_argument("--fail-on-duplicates", action="store_true", help="exit 2 on stack findings")
    parser.add_argument("--json", action="store_true", help="emit JSON rows")
    args = parser.parse_args(argv)
    if args.stack:
        if args.lockfile is not None:
            parser.error("choose one lockfile or --stack")
        result = audit_stack(args.atlas_root or ROOT)
        print(json.dumps(result, indent=2) if args.json else render_stack(result))
        if result["errors"]:
            return 1
        return 2 if args.fail_on_duplicates and result["duplicates"] else 0

    if args.lockfile is None:
        parser.error("provide a lockfile or use --stack")
    if args.atlas_root is not None or args.fail_on_duplicates:
        parser.error("--atlas-root and --fail-on-duplicates require --stack")
    try:
        rows = find_duplicates(parse_lockfile(args.lockfile.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        print(f"{args.lockfile}: {error}", file=sys.stderr)
        return 1
    print(render_json(rows) if args.json else render_text(rows))
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
