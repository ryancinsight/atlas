"""Accept item-missing SemVer failures that are cross-crate re-exports.

cargo-semver-checks does not follow a `pub use` of an item defined in another crate, so
moving a type to a lower crate and re-exporting it at the old path reads as a removal
(Moirai's moirai-async 0.12.0 -> 0.12.1 release, where `sync::oneshot` moved to
moirai-utils). This module reads the checker's report and the candidate's rustdoc JSON
and accepts the failure only when every reported failure is an item-missing lint and
every reported path still resolves, through public, non-hidden items of the crate's
module tree, to an item of the same kind that another library of the candidate's own
Cargo workspace defines. A re-export of a crate outside the workspace (std or any
dependency) is not accepted: replacing an own type with a `pub use` of a foreign one
changes the API.

rustdoc JSON records `pub use` as an item whose `inner.use` holds `name` (the name it
binds, so renames are seen), `id` (the final target, already resolved through local `use`
chains; null when rustdoc could not resolve it) and `is_glob`. An item defined in another
crate is not in `index`; it appears in `paths` under that id with a nonzero `crate_id`,
its path in that crate, and its `kind`, and `external_crates[crate_id].name` names that
crate. `#[doc(hidden)]` appears in `attrs` as `{"other": "#[doc(hidden)]"}`, one entry per
doc argument. These shapes were read from formats 57 (1.97.0 with RUSTC_BOOTSTRAP) and 61
(nightly-2026-08-01); any other `format_version` leaves the failure standing.

Name resolution follows rustc: a named binding (an item or a non-glob `use`) of any
visibility shadows every glob import of that name, and the winning binding must itself be
public and not hidden. A glob import of any visibility can supply the name, so a binding
supplied by a private or hidden glob, or a private item reached through a glob, blocks the
path instead of being skipped. A named `use` whose `id` is null (a primitive such as
`pub use u8 as Sender;`, or an import rustdoc could not resolve) still binds the name and
shadows every glob, but resolves to nothing, so the path fails; a glob whose target is null,
unknown or an external enum may supply any name, so it blocks every name it is not shadowed
for. When globs supply a name, rustc rejects the use site as ambiguous (E0659) unless they all
resolve to the same item, so every glob-supplied binding, of any kind, must be the one
accepted item (the one module, at a middle segment) before bindings are filtered by kind.
Anything this module cannot resolve, any other lint, and any output it cannot parse leaves
the failure standing.

Follow-up, not covered here: the moved item's member API (methods, generics, trait impls)
is not compared against the baseline. The re-exporting crate's gate only proves that the
path still names an item of the same kind in a workspace sibling; the target crate's own
release gate compares that crate's API with its own baseline only. Nor is a sibling target
that is itself `#[doc(hidden)]` seen: the candidate's `paths` entry carries no attrs, and the
path still compiles.
"""

from __future__ import annotations

from pathlib import Path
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


VERIFIED_FORMATS = range(57, 62)  # rustdoc JSON format_version 57..=61
DOC_ATTR = re.compile(r"^#\[doc\((.*)\)\]$", re.DOTALL)


def _attr_text(attr) -> str:
    """Return an attribute's source text: format 57-61 wrap it as {"other": text}."""
    if isinstance(attr, str):
        return attr
    if isinstance(attr, dict) and set(attr) == {"other"} and isinstance(attr["other"], str):
        return attr["other"]
    return ""


def _hidden(item: dict) -> bool:
    """Whether `#[doc(hidden)]` marks an item, in any attrs shape (unknown shapes count)."""
    for attr in item.get("attrs") or []:
        if "hidden" in str(attr) and "doc" in str(attr) and not _attr_text(attr):
            return True  # an unrecognized shape that may carry doc(hidden)
        match = DOC_ATTR.match(_attr_text(attr).strip())
        if match is None:
            continue
        arguments = re.sub(r'"(?:[^"\\]|\\.)*"', '""', match.group(1))
        if any(argument.strip() == "hidden" for argument in arguments.split(",")):
            return True
    return False


def _open(item: dict) -> bool:
    return item.get("visibility") == "public" and not _hidden(item)


BLOCKED = ("blocked", None)  # a non-public, hidden or unresolvable binding wins the name


class Resolver:
    """Resolve crate paths through the public module tree of one rustdoc JSON document."""

    def __init__(self, document: dict, libraries: frozenset[str] = frozenset(),
                 build_root: Path | None = None):
        version = document.get("format_version")
        if version not in VERIFIED_FORMATS:
            raise Unaccepted(f"rustdoc JSON format_version {version!r} is outside the verified "
                             f"range {VERIFIED_FORMATS.start}..={VERIFIED_FORMATS.stop - 1}")
        self.index = document["index"]
        self.paths = document.get("paths", {})
        self.crates = document.get("external_crates", {})
        self.root = str(document["root"])
        self.crate = self.index[self.root]["name"]
        self.libraries = frozenset(libraries) - {self.crate}
        self.build_root = None if build_root is None else Path(build_root).resolve()

    def _local(self, ident) -> dict | None:
        item = self.index.get(str(ident))
        return item if item is not None and item.get("crate_id") == 0 else None

    def _external(self, ident) -> dict | None:
        entry = self.paths.get(str(ident))
        return entry if entry is not None and entry.get("crate_id") != 0 else None

    def _children(self, module: dict, name: str, seen: frozenset,
                  open_route: bool = True) -> tuple[list[tuple[str, object]], bool]:
        """Return the bindings of `name` in a module: (`local`, id), (`external`, paths
        entry) or BLOCKED, and whether globs supplied them (no named binding shadows them).
        `open_route` is false when a private or hidden glob led here."""
        named, globs = [], []
        for child_id in module["inner"]["module"]["items"]:
            child = self.index.get(str(child_id))
            if child is None:
                continue
            use = child["inner"].get("use")
            if use is not None and use.get("is_glob"):
                globs.append((use.get("id"), open_route and _open(child)))
                continue
            if (child.get("name") if use is None else use.get("name")) != name:
                continue
            if not (open_route and _open(child)):
                named.append(BLOCKED)
            elif use is None:
                named.append(("local", str(child_id)))
            else:  # a null or unknown id still binds the name, to nothing this can check
                named.append((self._target(use["id"]) if use.get("id") is not None else None)
                             or BLOCKED)
        if named:  # a named binding of any visibility shadows every glob import
            return named, False
        found = []
        for target, public in globs:
            binding = self._target(target) if target is not None else None
            if binding is None:
                found.append(BLOCKED)  # an unresolved glob may supply any name
            elif binding[0] == "local":
                local = self.index[binding[1]]
                if "module" in local["inner"] and binding[1] not in seen:
                    found += self._children(local, name, seen | {binding[1]}, public)[0]
                elif "enum" in local["inner"]:
                    variants = [str(variant) for variant in local["inner"]["enum"]["variants"]
                                if self.index[str(variant)].get("name") == name]
                    found += [("local", variant) if public else BLOCKED
                              for variant in variants]
            elif binding[1]["kind"] == "module":
                entry = self._lookup(binding[1], [name])
                # `paths` lists only the external items this crate references, so a miss
                # means unknown, not absent: the module may still supply the name.
                found.append(("external", entry) if entry is not None and public else BLOCKED)
            else:
                found.append(BLOCKED)  # an external enum's variants are not listed
        return found, True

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

    def _sibling(self, entry: dict) -> bool:
        """Whether a workspace sibling library, not the candidate, defines an external item."""
        crate = self.crates.get(str(entry["crate_id"]))
        if crate is None or crate.get("name") not in self.libraries or self.build_root is None:
            return False
        # A name alone can be taken (a member may call its library `alloc`); a sibling was
        # compiled into this build's own target directory, which the sysroot never is.
        built = crate.get("path")
        return isinstance(built, str) and Path(built).resolve().is_relative_to(self.build_root)

    def resolve(self, path: str, kind: str) -> str | None:
        """Return the sibling `crate::path` a public crate path names, if of `kind`."""
        segments = path.split("::")
        if len(segments) < 2 or segments[0] != self.crate:
            return None
        frontier: list[tuple[str, object]] = [("local", self.root)]
        supplied: set = set()
        for depth, name in enumerate(segments[1:], start=1):
            last = depth == len(segments) - 1
            following, supplied = [], set()
            for binding in frontier:
                if binding[0] == "local":
                    module = self.index[binding[1]]
                    if "module" in module["inner"]:
                        found, globbed = self._children(module, name, frozenset({binding[1]}))
                        following += found
                        supplied |= {self._key(b) for b in found} if globbed else set()
                elif binding[1]["kind"] == "module":
                    entry = self._lookup(binding[1], [name])
                    following += [("external", entry)] if entry else []
            if BLOCKED in following:
                return None
            if last:
                frontier = following
            else:
                frontier = list({self._key(b): b for b in following if self._is_module(b)}
                                .values())
                if supplied and (len(frontier) != 1 or supplied != {self._key(frontier[0])}):
                    return None  # ambiguous glob imports (E0659), checked before the kind
        targets = list({self._key(b): b for b in frontier
                        if b[0] == "external" and b[1]["kind"] == kind}.values())
        if len(targets) != 1 or not self._sibling(targets[0][1]):
            return None
        if supplied and supplied != {self._key(targets[0])}:
            return None  # ambiguous glob imports (E0659), checked before the kind
        return "::".join(targets[0][1]["path"])

    @staticmethod
    def _key(binding: tuple[str, object]) -> tuple:
        """Identify the item a binding names, so globs reaching one item count once."""
        if binding[0] == "external":
            entry = binding[1]
            return ("external", entry.get("crate_id"), tuple(entry.get("path", [])),
                    entry.get("kind"))
        return binding

    def _is_module(self, binding: tuple[str, object]) -> bool:
        if binding[0] == "external":
            return binding[1]["kind"] == "module"
        return "module" in self.index[binding[1]]["inner"]


def review(stdout: str, stderr: str, document: dict, libraries: frozenset[str],
           build_root: Path | None) -> Review:
    """Accept a failing report only if every failure resolves to a workspace sibling's item.

    `libraries` holds the library crate names of the candidate's Cargo workspace members, and
    `build_root` the target directory the candidate's rustdoc build compiled them into.
    """
    try:
        failures = parse_report(stdout, stderr)
        resolver = Resolver(document, libraries, build_root)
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
                              f"{failure.kind} defined in another library of the "
                              "workspace")
        accepted.append(Accepted(failure.kind, failure.path, target))
    return Review(accepted, None)


def notice(name: str, accepted: list[Accepted]) -> str:
    """Render the reviewer-facing list of accepted re-exports."""
    lines = [(f"::notice title=SemVer re-exports accepted::{name}: {len(accepted)} reported "
              "removals are re-exports of items defined in a workspace sibling"),
             (f"{name}: cargo-semver-checks does not follow re-exports of items defined in "
              f"another crate; accepted {len(accepted)} reported removals that still resolve to "
              "a sibling library of the workspace:")]
    lines += [f"  {item.kind} {item.path} -> {item.target}" for item in accepted]
    return "\n".join(lines)
