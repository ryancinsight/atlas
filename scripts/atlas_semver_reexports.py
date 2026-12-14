"""Accept item-missing SemVer failures that are cross-crate re-exports.

cargo-semver-checks does not follow a `pub use` of an item defined in another crate, so
moving a type to a lower crate and re-exporting it at the old path reads as a removal
(Moirai's moirai-async 0.12.0 -> 0.12.1 release, where `sync::oneshot` moved to
moirai-utils). This module reads the checker's report and the candidate's rustdoc JSON
and accepts the failure only when every reported failure is an item-missing lint and
every reported path still resolves, through public, non-hidden items of the crate's
module tree, to an item of the same kind that another crate defines.

rustdoc JSON (format 57 on 1.97) records `pub use` as an item whose `inner.use` holds
`name` (the name it binds, so renames are seen), `id` (the final target, already
resolved through local `use` chains; null when rustdoc could not resolve it) and
`is_glob`. An item defined in another crate is not in `index`; it appears in `paths`
under that id with a nonzero `crate_id`, its path in that crate, and its `kind`.
Anything this module cannot resolve, any other lint, and any output it cannot parse
leaves the failure standing.
"""

from __future__ import annotations

import re
from typing import NamedTuple

# Item-missing lints whose per-result line names the full path: lint -> (word, rustdoc kind).
# The const, static and macro lints print only a name, so their paths cannot be resolved,
# and member lints (method, field, variant, associated const) have no importable path.
MISSING_LINTS = {
    "function_missing": ("function", "function"),
    "struct_missing": ("struct", "struct"),
    "enum_missing": ("enum", "enum"),
    "trait_missing": ("trait", "trait"),
    "union_missing": ("union", "union"),
    "module_missing": ("mod", "module"),
}

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
HEADER = re.compile(r"^--- (failure|warning) ([a-z0-9_]+): .* ---$")
RESULT = re.compile(r"^  (\w+) ([A-Za-z0-9_:]+), previously in file .+:\d+$")
SUMMARY = re.compile(r"^\s*Summary semver requires new (?:major|minor) version: "
                     r"(\d+) major and (\d+) minor checks failed\s*$")


class Failure(NamedTuple):
    """One reported item path and the rustdoc kind the lint expects there."""

    lint: str
    kind: str
    path: str


class Accepted(NamedTuple):
    """One reported path and the external item it still names."""

    kind: str
    path: str
    target: str


class Review(NamedTuple):
    """The accepted re-exports, or the reason the failure stands."""

    accepted: list[Accepted]
    reason: str | None


class Unaccepted(Exception):
    """The report holds something this module does not accept."""


def parse_report(stdout: str, stderr: str) -> list[Failure]:
    """Return every failing path of an item-missing-only report, or raise Unaccepted."""
    lines = ANSI.sub("", stdout).splitlines()
    summaries = [SUMMARY.match(line) for line in ANSI.sub("", stderr).splitlines()]
    summaries = [match for match in summaries if match]
    if len(summaries) != 1:
        raise Unaccepted("no single 'semver requires new ... version' summary")
    expected = int(summaries[0].group(1)) + int(summaries[0].group(2))
    headers = [(index, HEADER.match(line)) for index, line in enumerate(lines)]
    headers = [(index, match) for index, match in headers if match]
    failures, blocks = [], 0
    for position, (start, match) in enumerate(headers):
        if match.group(1) != "failure":
            continue
        blocks += 1
        lint = match.group(2)
        if lint not in MISSING_LINTS:
            raise Unaccepted(f"lint {lint} is not an item-missing lint")
        word, kind = MISSING_LINTS[lint]
        end = headers[position + 1][0] if position + 1 < len(headers) else len(lines)
        body = lines[start + 1:end]
        try:
            first = body.index("Failed in:") + 1
        except ValueError:
            raise Unaccepted(f"{lint}: no 'Failed in:' list") from None
        found, ended = [], False
        for line in body[first:]:
            if not line.strip():
                ended = ended or bool(found)
                continue
            result = RESULT.match(line)
            if ended or not result or result.group(1) != word:
                raise Unaccepted(f"{lint}: unrecognized line {line.strip()!r}")
            found.append(Failure(lint, kind, result.group(2)))
        if not found:
            raise Unaccepted(f"{lint}: no failing path listed")
        failures += found
    if blocks != expected or not failures:
        raise Unaccepted(f"{blocks} failure blocks parsed but the summary counts {expected}")
    return failures


def _hidden(item: dict) -> bool:
    return any("doc(hidden)" in str(attr).replace(" ", "") for attr in item.get("attrs") or [])


class Resolver:
    """Resolve crate paths through the public module tree of one rustdoc JSON document."""

    def __init__(self, document: dict):
        self.index = document["index"]
        self.paths = document.get("paths", {})
        self.root = str(document["root"])
        self.crate = self.index[self.root]["name"]

    def _local(self, ident) -> dict | None:
        item = self.index.get(str(ident))
        return item if item is not None and item.get("crate_id") == 0 else None

    def _external(self, ident) -> dict | None:
        entry = self.paths.get(str(ident))
        return entry if entry is not None and entry.get("crate_id") != 0 else None

    def _children(self, module: dict, name: str, seen: frozenset) -> list[tuple[str, object]]:
        """Return (`local` id | `external` paths entry) bindings of `name` in a module."""
        explicit, globs = [], []
        for child_id in module["inner"]["module"]["items"]:
            child = self.index.get(str(child_id))
            if child is None or child.get("visibility") != "public" or _hidden(child):
                continue
            use = child["inner"].get("use")
            if use is None:
                if child.get("name") == name:
                    explicit.append(("local", str(child_id)))
            elif use.get("is_glob"):
                globs.append(use.get("id"))
            elif use.get("name") == name and use.get("id") is not None:
                explicit.append(self._target(use["id"]))
        if explicit:  # an explicit binding shadows every glob import
            return [binding for binding in explicit if binding is not None]
        found = []
        for target in globs:
            binding = self._target(target) if target is not None else None
            if binding is None:
                continue
            if binding[0] == "local" and binding[1] not in seen:
                local = self.index[binding[1]]
                if "module" in local["inner"]:
                    found += self._children(local, name, seen | {binding[1]})
            elif binding[0] == "external" and binding[1]["kind"] == "module":
                entry = self._lookup(binding[1], [name])
                found += [("external", entry)] if entry else []
        return found

    def _target(self, ident) -> tuple[str, object] | None:
        if self._local(ident) is not None:
            return ("local", str(ident))
        entry = self._external(ident)
        return ("external", entry) if entry is not None else None

    def _lookup(self, module: dict, rest: list[str]) -> dict | None:
        """Find an item another crate lists under `module` + `rest` in `paths`."""
        wanted = list(module["path"]) + rest
        return next((entry for entry in self.paths.values()
                     if entry.get("crate_id") == module["crate_id"]
                     and list(entry.get("path", [])) == wanted), None)

    def resolve(self, path: str, kind: str) -> str | None:
        """Return the external `crate::path` a public crate path names, if of `kind`."""
        segments = path.split("::")
        if len(segments) < 2 or segments[0] != self.crate:
            return None
        frontier: list[tuple[str, object]] = [("local", self.root)]
        for depth, name in enumerate(segments[1:], start=1):
            last = depth == len(segments) - 1
            following = []
            for binding in frontier:
                if binding[0] == "local":
                    module = self.index[binding[1]]
                    if "module" in module["inner"]:
                        following += self._children(module, name, frozenset({binding[1]}))
                elif binding[1]["kind"] == "module":
                    entry = self._lookup(binding[1], [name])
                    following += [("external", entry)] if entry else []
            if last:
                frontier = following
            else:
                frontier = [b for b in following if self._is_module(b)]
        targets = sorted({"::".join(b[1]["path"]) for b in frontier
                          if b[0] == "external" and b[1]["kind"] == kind})
        return targets[0] if len(targets) == 1 else None

    def _is_module(self, binding: tuple[str, object]) -> bool:
        if binding[0] == "external":
            return binding[1]["kind"] == "module"
        return "module" in self.index[binding[1]]["inner"]


def review(stdout: str, stderr: str, document: dict) -> Review:
    """Accept a failing report only if every failure is a resolvable cross-crate re-export."""
    try:
        failures = parse_report(stdout, stderr)
        resolver = Resolver(document)
    except Unaccepted as error:
        return Review([], str(error))
    except (KeyError, TypeError, ValueError) as error:
        return Review([], f"unreadable rustdoc JSON: {error!r}")
    accepted = []
    for failure in failures:
        try:
            target = resolver.resolve(failure.path, failure.kind)
        except (KeyError, TypeError, AttributeError) as error:
            return Review([], f"unreadable rustdoc JSON at {failure.path}: {error!r}")
        if target is None:
            return Review([], f"{failure.lint}: {failure.path} does not resolve to a "
                              f"{failure.kind} defined in another crate")
        accepted.append(Accepted(failure.kind, failure.path, target))
    return Review(accepted, None)


def notice(name: str, accepted: list[Accepted]) -> str:
    """Render the reviewer-facing list of accepted re-exports."""
    lines = [(f"::notice title=SemVer re-exports accepted::{name}: {len(accepted)} reported "
              "removals are re-exports of items defined in another crate"),
             (f"{name}: cargo-semver-checks does not follow re-exports of items defined in "
              f"another crate; accepted {len(accepted)} reported removals that still resolve:")]
    lines += [f"  {item.kind} {item.path} -> {item.target}" for item in accepted]
    return "\n".join(lines)
