#!/usr/bin/env python3
"""Report crate names with multiple pinned versions.

Usage:
    python atlas-lock-duplicates.py path/to/Cargo.lock [--json]
    python atlas-lock-duplicates.py --stack [--atlas-root PATH] [--json]
                                    [--within-member] [--fail-on-duplicates]

Single-lock mode exits 1 when it finds duplicates. Stack mode compares the
registered member worktrees' root locks and reports missing locks. Findings
in stack mode exit 0 unless --fail-on-duplicates is given, which exits 2.
Both modes exit 1 for unreadable or malformed input.

--within-member reports distinct (version, source) pins that coexist in a
single member lock. A lock can include optional and target-specific crates.
Confirm active dependencies with cargo tree for the requested feature set.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict, cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_stack import ROOT, registered_member_names
from lockfile import locked_package_records

SKIP_DIRS = frozenset({"target", ".git", "worktrees", "node_modules"})


def first_party_package_names(root: Path, members: list[str], errors: list[str]) -> set[str]:
    """Keep known owners while recording any gaps in checked-out manifests."""
    names: set[str] = set()

    def walk_error(error: OSError) -> None:
        # Absent submodules have no worktree to scan. A disappearing nested
        # directory, on the other hand, makes the census incomplete.
        if isinstance(error, FileNotFoundError) and error.filename == str(member_dir):
            return
        errors.append(f"{member_dir}: {error}")

    for member in members:
        member_dir = root / "repos" / member
        found_root = False
        for directory, children, files in os.walk(member_dir, onerror=walk_error):
            children[:] = sorted(name for name in children if name not in SKIP_DIRS)
            if "Cargo.toml" not in files:
                continue
            manifest = Path(directory) / "Cargo.toml"
            found_root |= manifest.parent == member_dir
            try:
                data = tomllib.loads(manifest.read_text(encoding="utf-8"))
                if "package" not in data and isinstance(data.get("workspace"), dict):
                    continue
                package = data.get("package")
                name = package.get("name") if isinstance(package, dict) else None
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("expected [package].name or a virtual workspace")
                names.add(name)
            except (OSError, ValueError) as error:
                errors.append(f"{manifest}: {error}")
        if not found_root and (member_dir / "Cargo.lock").is_file():
            errors.append(f"{member_dir}: root Cargo.lock without a root Cargo.toml")
    if not names:
        errors.append(f"{root}: no first-party packages found in registered members")
    return names


def load_baseline(path: Path) -> dict[str, set[str]]:
    """Load a duplicate-crate ratchet baseline mapping crate name -> allowed versions."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw = payload.get("crates")
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: baseline JSON must contain a 'crates' object")
    baseline: dict[str, set[str]] = {}
    for name, versions in raw.items():
        if not isinstance(name, str) or not isinstance(versions, list) or not all(
            isinstance(version, str) for version in versions
        ):
            raise ValueError(f"{path}: baseline entry for {name!r} must map to a list of version strings")
        baseline[name] = set(versions)
    return baseline


def apply_stack_baseline(
    duplicates: list[StackDuplicate],
    baseline: dict[str, set[str]],
) -> tuple[list[StackDuplicate], int, int]:
    """Filter duplicates covered by ``baseline``; return (regressions, baselined, resolved)."""
    regressions: list[StackDuplicate] = []
    seen: set[str] = set()
    baselined = 0
    for row in duplicates:
        name = row["name"]
        versions = {pin["version"] for pin in row["pins"]}
        allowed = baseline.get(name)
        if allowed is not None:
            seen.add(name)
            if versions <= allowed:
                baselined += 1
                continue
        regressions.append(row)
    resolved = len(set(baseline) - seen)
    return regressions, baselined, resolved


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


def _colliding_members(masks: Iterator[int]) -> int:
    """Return the members occurring in at least two distinct pin masks."""
    seen = collisions = 0
    for mask in masks:
        # Inductively, seen covers the preceding pins. Intersect before the
        # union so a member cannot witness a collision with its own first pin.
        collisions |= seen & mask
        seen |= mask
    return collisions


def audit_stack(
    root: Path, *, first_party_only: bool = False, within_member: bool = False,
) -> StackAudit:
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
    allowed_names = first_party_package_names(root, members, result["errors"]) if first_party_only else None
    member_bits = [(member, 1 << index) for index, member in enumerate(members)]
    # One integer per distinct pin tracks its registered members.
    usage: dict[str, dict[tuple[str, str | None], int]] = {}
    for member, bit in member_bits:
        lock = root / "repos" / member / "Cargo.lock"
        try:
            for name, version, source in _package_identities(lock.read_text(encoding="utf-8")):
                if allowed_names is not None and name not in allowed_names:
                    continue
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
        if len(pins) < 2:
            continue
        collisions = _colliding_members(iter(pins.values())) if within_member else None
        if collisions == 0:
            continue
        if collisions is None and len({version for version, _ in pins}) < 2:
            continue
        rows: list[PinUsage] = []
        ordered_pins = sorted(pins, key=lambda pin: (pin[0], pin[1] or ""))
        for version, source in ordered_pins:
            bits = pins[version, source]
            if collisions is not None:
                bits &= collisions
                if not bits:
                    continue
            rows.append({
                "version": version,
                "source": source,
                "members": [member for member, bit in member_bits if bits & bit],
            })
        result["duplicates"].append({"name": name, "pins": rows})
    return result


def render_stack(result: StackAudit, *, within_member: bool = False) -> str:
    audited = result["members_audited"]
    lines = [f"members audited: {len(audited)} ({', '.join(audited) or 'none'})"]
    if result["members_skipped"]:
        skipped = ", ".join(result["members_skipped"])
        lines.append(f"members skipped (no root Cargo.lock): {skipped}")
    lines.extend(f"error: {error}" for error in result["errors"])
    rows = result["duplicates"]
    empty = "no duplicate crate identities" if within_member else "no duplicate crate versions"
    if result["errors"]:
        empty = "incomplete audit"
    lines.append(f"{len(rows)} duplicate crate(s)" if rows else empty)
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
    parser.add_argument("--within-member", action="store_true",
                        help="restrict --stack to multiple package identities in one member lock")
    parser.add_argument("--atlas-root", type=Path, help="Atlas checkout to scan in stack mode")
    parser.add_argument("--first-party-only", action="store_true",
                        help="report only crates declared under registered repos/*")
    parser.add_argument("--baseline", type=Path,
                        help="JSON ratchet baseline ({'crates': {name: [versions...]}})")
    parser.add_argument("--fail-on-duplicates", action="store_true", help="exit 2 on stack findings")
    parser.add_argument("--json", action="store_true", help="emit JSON rows")
    args = parser.parse_args(argv)
    if args.within_member and not args.stack:
        parser.error("--within-member requires --stack")
    if args.within_member and args.baseline is not None:
        parser.error("--baseline records versions only and cannot qualify --within-member sources")
    root = args.atlas_root or ROOT
    if args.stack:
        if args.lockfile is not None:
            parser.error("choose one lockfile or --stack")
        result = audit_stack(
            root, first_party_only=args.first_party_only, within_member=args.within_member,
        )
        regressions = result["duplicates"]
        baselined = resolved = 0
        if args.baseline is not None:
            try:
                baseline = load_baseline(args.baseline)
            except (OSError, ValueError) as error:
                print(f"{args.baseline}: {error}", file=sys.stderr)
                return 1
            regressions, baselined, resolved = apply_stack_baseline(result["duplicates"], baseline)
            result["duplicates"] = regressions
            if not args.json and not result["errors"]:
                print(f"baseline: {baselined} duplicate crate(s) covered, {resolved} baseline entry(ies) resolved")
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(render_stack(result, within_member=args.within_member))
        if result["errors"]:
            return 1
        return 2 if args.fail_on_duplicates and regressions else 0

    if args.lockfile is None:
        parser.error("provide a lockfile or use --stack")
    if args.fail_on_duplicates:
        parser.error("--fail-on-duplicates requires --stack")
    try:
        rows = find_duplicates(parse_lockfile(args.lockfile.read_text(encoding="utf-8")))
        if args.first_party_only:
            errors: list[str] = []
            allowed = first_party_package_names(root, sorted(registered_member_names(root)), errors)
            if errors:
                raise ValueError("\n".join(errors))
            rows = [row for row in rows if row.name in allowed]
        if args.baseline is not None:
            baseline = load_baseline(args.baseline)
            rows = [
                row for row in rows
                if row.name not in baseline or not (set(row.versions) <= baseline[row.name])
            ]
    except (OSError, ValueError) as error:
        print(f"{args.lockfile}: {error}", file=sys.stderr)
        return 1
    print(render_json(rows) if args.json else render_text(rows))
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
