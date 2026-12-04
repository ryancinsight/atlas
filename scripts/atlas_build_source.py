"""Identify source trees, ignored inputs, and build environments."""

from __future__ import annotations

import hashlib
import copy
import json
import os
import re
import subprocess
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import Enum
from pathlib import Path
from typing import Mapping, Sequence

from atlas_cargo_home import cargo_home
from atlas_build_lease import BuildIdentityError


@dataclass(frozen=True)
class SourceIdentity:
    root: str
    revision: str
    tree_digest: str
    dirty: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "root": self.root,
            "revision": self.revision,
            "tree_digest": self.tree_digest,
            "dirty": self.dirty,
        }


def _git(root: Path, *arguments: str) -> bytes:
    environment = os.environ.copy()
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_PREFIX",
        "GIT_COMMON_DIR",
    ):
        environment.pop(key, None)
    try:
        result = subprocess.run(
            ["git", *arguments],
            cwd=root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise BuildIdentityError(f"cannot run git in {root}: {error}") from error
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise BuildIdentityError(f"git {' '.join(arguments)} failed in {root}: {detail}")
    return result.stdout


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _feed_framed(digest: "hashlib._Hash", data: bytes) -> None:
    digest.update(len(data).to_bytes(8, "big"))
    digest.update(data)


def _canonical(path: Path, *, strict: bool = False) -> Path:
    try:
        return path.resolve(strict=strict)
    except OSError as error:
        raise BuildIdentityError(f"cannot resolve {path}: {error}") from error


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _ignored_source_path(path: Path, top: Path) -> bool:
    try:
        parts = path.relative_to(top).parts[:-1]
    except ValueError:
        return True
    return any(
        part
        in {
            ".git",
            "target",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
        }
        for part in parts
    )


def _ignored_pathspecs(top: Path, ignored: Sequence[Path]) -> tuple[str, ...]:
    pathspecs: list[str] = []
    for path in ignored:
        try:
            relative = path.relative_to(top).as_posix()
        except ValueError as error:
            raise BuildIdentityError(
                f"ignored source path is outside the repository: {path}"
            ) from error
        pathspecs.append(f":(exclude){relative}")
    return tuple(pathspecs)


def _diff_bytes(top: Path, ignored_pathspecs: Sequence[str]) -> bytes:
    arguments = ["diff", "--binary", "HEAD", "--", "."]
    arguments.extend(ignored_pathspecs)
    return _git(top, *arguments)


def repository_top(root: Path) -> Path:
    """Return the work-tree root holding `root` without starting Git.

    Every ordinary work tree, linked work tree, and submodule has a `.git`
    directory or gitfile at its root. Walking to the nearest marker preserves
    nested repositories while avoiding a separate `rev-parse` process before
    the status snapshot.
    """
    root = _canonical(root, strict=True)
    directory = root
    while True:
        marker = directory / ".git"
        try:
            marker.lstat()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise BuildIdentityError(f"cannot inspect Git marker {marker}: {error}") from error
        else:
            return directory
        parent = directory.parent
        if parent == directory:
            raise BuildIdentityError(f"cannot find a Git work tree containing {root}")
        directory = parent


class _SubmoduleScope(Enum):
    """The submodule changes a repository status snapshot observes."""

    IGNORE = "all"
    SUPERPROJECT = "dirty"


def _repository_status(
    top: Path,
    submodules: _SubmoduleScope = _SubmoduleScope.IGNORE,
) -> tuple[str, bool, tuple[tuple[bytes, list[bytes]], ...]]:
    """Return HEAD, tracked dirt, and untracked inputs from one Git snapshot.

    The untracked and ignored groups retain Git's path order. The tracked flag
    covers staged, unstaged, and conflicted entries; callers obtain the exact
    binary diff only when the flag is set.

    One `git status` walks the tree once for both groups, where
    `ls-files --others` and `ls-files --others --ignored` walked it twice
    in two processes. Each group is the list those commands print, sorted
    as Git sorts it (byte order), so the source digest is unchanged.
    Source identity ignores submodules as before. Package identity observes
    superproject gitlink entries, while still ignoring dirt inside their work
    trees; an existing HEAD gitlink always requests the exact raw diff.

    `status` validates settings `ls-files` never reads: the `status.*`
    keys it knows, `color.status` and its slots, and `column.ui` and
    `column.status`. A malformed one fails the identity loudly with Git's
    message, which names the key (and, for some keys, the file); it never
    yields a wrong identity. `git commit` refuses the same values, but
    `commit-tree`, `merge` and `am` do not, so such a key can reach a push.
    """
    output = _git(
        top,
        "--no-optional-locks",
        "status",
        "--porcelain=v2",
        "--branch",
        "-z",
        "--untracked-files=all",
        "--ignored=traditional",
        f"--ignore-submodules={submodules.value}",
        "--no-renames",
    )
    revision: bytes | None = None
    tracked_dirty = False
    untracked: list[bytes] = []
    ignored: list[bytes] = []
    # Under `--no-renames` every entry is one field: none carries an original path.
    for field in output.split(b"\0"):
        if field.startswith(b"# branch.oid "):
            if revision is not None:
                raise BuildIdentityError(f"git status printed HEAD more than once in {top}")
            revision = field.removeprefix(b"# branch.oid ")
        elif field.startswith(b"# "):
            continue
        elif field.startswith((b"1 ", b"2 ", b"u ")):
            tracked_dirty = True
        elif field.startswith(b"? "):
            untracked.append(field[2:])
        elif field.startswith(b"! "):
            ignored.append(field[2:])
        elif field:
            raise BuildIdentityError(f"git status printed an unknown record in {top}: {field!r}")
    hexadecimal = b"0123456789abcdef"
    if (
        revision is None
        or not revision
        or revision == b"(initial)"
        or len(revision) not in {40, 64}
        or any(byte not in hexadecimal for byte in revision)
    ):
        raise BuildIdentityError(f"git status did not print a committed HEAD in {top}: {revision!r}")
    return (
        os.fsdecode(revision),
        tracked_dirty,
        ((b"untracked", sorted(untracked)), (b"ignored", sorted(ignored))),
    )


def source_identity(
    root: Path,
    excluded_roots: Sequence[Path] = (),
    ignored_paths: Sequence[Path] = (),
) -> SourceIdentity:
    top = repository_top(root)
    revision, tracked_dirty, status_entries = _repository_status(top)
    excluded = tuple(_canonical(path) for path in excluded_roots)
    ignored = tuple(_canonical(path) for path in ignored_paths)
    ignored_pathspecs = _ignored_pathspecs(top, ignored)
    diff = _diff_bytes(top, ignored_pathspecs) if tracked_dirty else b""
    untracked_entries: list[tuple[bytes, bytes, Path]] = []
    for marker, raw_paths in status_entries:
        for raw_path in raw_paths:
            path = (top / Path(os.fsdecode(raw_path))).resolve()
            if any(_is_within(path, excluded_root) for excluded_root in excluded):
                continue
            if any(_is_within(path, ignored_path) for ignored_path in ignored):
                continue
            if _ignored_source_path(path, top):
                continue
            untracked_entries.append((marker, raw_path, path))
    if not diff and not untracked_entries:
        return SourceIdentity(
            root=top.as_posix(),
            revision=revision,
            tree_digest=_sha256_bytes(revision.encode()),
            dirty=False,
        )

    digest = hashlib.sha256()
    _feed_framed(digest, diff)
    for marker, raw_path, path in untracked_entries:
        _feed_framed(digest, marker)
        _feed_framed(digest, raw_path)
        try:
            _feed_framed(digest, path.read_bytes())
        except OSError as error:
            raise BuildIdentityError(f"cannot read untracked source {path}: {error}") from error
    return SourceIdentity(
        root=top.as_posix(),
        revision=revision,
        tree_digest=digest.hexdigest(),
        dirty=True,
    )


def _command_selects_toolchain(command: Sequence[str]) -> str | None:
    arguments = [str(argument) for argument in command]
    if arguments[:1] == ["env"]:
        while len(arguments) > 1 and "=" in arguments[1] and not arguments[1].startswith("-"):
            arguments.pop(1)
        arguments.pop(0)
    for index, argument in enumerate(arguments):
        if Path(argument).name.lower() in {"cargo", "cargo.exe"}:
            following = arguments[index + 1 : index + 2]
            if following and following[0].startswith("+"):
                return following[0]
            break
    return None


def _configured_rustc(
    root: Path,
    config_arguments: Sequence[str],
    environment: Mapping[str, str],
) -> str | None:
    cargo = environment.get("CARGO", "cargo")
    query = [cargo]
    for argument in config_arguments:
        query.extend(("--config", str(argument)))
    query.extend(("-Z", "unstable-options", "config", "get", "--format=json"))
    query_environment = dict(environment)
    query_environment["RUSTC_BOOTSTRAP"] = "1"
    try:
        result = subprocess.run(
            query,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            cwd=root,
            env=query_environment,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise BuildIdentityError(f"cannot resolve Cargo compiler configuration: {error}") from error
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise BuildIdentityError(f"cannot resolve Cargo compiler configuration: {detail}")
    try:
        document = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise BuildIdentityError(f"Cargo config returned malformed JSON: {error}") from error
    if not isinstance(document, dict):
        raise BuildIdentityError("Cargo config did not return a table")
    build = document.get("build", {})
    if not isinstance(build, dict):
        raise BuildIdentityError("Cargo config build must be a table")
    compiler = build.get("rustc")
    if compiler is not None and not isinstance(compiler, str):
        raise BuildIdentityError("Cargo build.rustc must be a string")
    return compiler


def toolchain_identity(
    root: Path,
    environment: Mapping[str, str] | None = None,
    config_arguments: Sequence[str] = (),
    command: Sequence[str] = (),
) -> str:
    source = os.environ if environment is None else environment
    compiler = source.get("RUSTC")
    if compiler is None:
        configured = _configured_rustc(root, config_arguments, source)
        environment_compiler = source.get("CARGO_BUILD_RUSTC")
        if (
            configured is not None
            and environment_compiler is not None
            and configured != environment_compiler
        ):
            raise BuildIdentityError(
                "cannot resolve conflicting Cargo build.rustc and "
                "CARGO_BUILD_RUSTC compiler selections"
            )
        compiler = environment_compiler or configured
    selected_toolchain = _command_selects_toolchain(command)
    if selected_toolchain is not None:
        raise BuildIdentityError(
            f"cannot resolve compiler selected by Cargo argument {selected_toolchain}; "
            "configured compiler names may be rustup proxies"
        )
    compiler = compiler or "rustc"
    try:
        result = subprocess.run(
            [compiler, "--version", "--verbose"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            cwd=root,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=dict(source),
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise BuildIdentityError(f"cannot run rustc: {error}") from error
    if result.returncode != 0:
        detail = result.stderr.strip()
        raise BuildIdentityError(f"rustc --version --verbose failed: {detail}")
    return " ".join(result.stdout.split())


#  `CARGO_TARGET_DIR` is already the record's own `target_dir` dimension
# (canonicalized to a real path, never compared as an environment string,
# and the shared-cache root the pre-push gate always sets identically), so
# including it here would only add a second, differently-spelled copy of
# the same dimension. `CARGO_BUILD_RUSTDOCFLAGS`/`CARGO_BUILD_RUSTDOC` are
# the `CARGO_BUILD_*`-prefixed spellings of the rustdoc-only inputs excluded
# below by their own names; excluding only the bare names while the prefix
# match let these two back in would defeat that exclusion for no reason.
_EXCLUDED_ENVIRONMENT_KEYS = frozenset(
    {"CARGO_TARGET_DIR", "CARGO_BUILD_RUSTDOCFLAGS", "CARGO_BUILD_RUSTDOC"}
)


def environment_digest(environment: Mapping[str, str] | None = None) -> str:
    """A digest of the environment variables that change how Cargo builds.

    `CARGO_BUILD_*` (target, rustflags, jobs, ...), `CARGO_TARGET_*`
    (per-triple rustflags and runners), `CARGO_UNSTABLE_*` (nightly `-Z`
    flags mirrored as env, e.g. `build-std`), `CARGO_HOST_*` (host-triple
    rustflags), and `CARGO_ALIAS_*` (a `[alias]` table entry set as env,
    which can itself carry compile-affecting flags, e.g.
    `CARGO_ALIAS_CLIPPY="check --config build.rustflags=[...]"`) are covered
    by prefix, alongside the existing `CARGO_PROFILE_*` prefix and the fixed
    single-variable set -- which adds `RUSTC_BOOTSTRAP` (gates unstable
    rustc flags) to the set already covering `RUSTFLAGS`. A
    `CARGO_BUILD_RUSTFLAGS` recompiling every dependency at a different
    codegen setting was previously invisible here, matching this run's
    exact-comparison record to one built under a different value.

    Rustdoc-only inputs -- `RUSTDOCFLAGS`, `CARGO_ENCODED_RUSTDOCFLAGS`,
    `RUSTDOC` (and their `CARGO_BUILD_*`-prefixed spellings, excluded
    alongside them below) -- are deliberately excluded, even though the
    pre-push hook's doc step sets one of them, and even though the record
    *does* name doc-unit fingerprint files (`discover_artifacts` walks a
    package's whole `.fingerprint/<pkg>-<hash>/` directory, which holds
    `doc-lib-*`/`output-doc-lib-*` beside the compile-unit files; a real run
    confirmed both are recorded). Excluding them from this digest is sound
    because Cargo's own fingerprint scheme makes the omission moot, not
    because a later mismatch here would catch a stale one: Cargo's per-unit
    fingerprint for a `doc` unit already incorporates that unit's own
    effective rustdoc flags, so `cargo doc` unconditionally re-invokes
    rustdoc -- rewriting `doc-lib-*`/`output-doc-lib-*` -- whenever those
    flags differ from the last run, before this scheme ever reads the
    resulting bytes. There is consequently no stale-doc case for
    `environment_digest` to guard against: whatever a given `cargo doc` run
    writes already reflects that run's own flags, so the `matched` branch in
    `run_build` simply *adopts* those bytes into the record
    (`files[relative] = settled_digest(...)`, unconditionally, once settled)
    rather than comparing them against a prior expectation -- adoption, not
    mismatch detection, because Cargo already did the enforcing before this
    module looked. What exclusion actually buys: the pre-push hook runs
    clippy, nextest, and `cargo doc` under one shared `command_key` for one
    package precisely so they read one record (`_sibling_matches` ignores
    only the command key, comparing every other build dimension); including
    a rustdoc-only input here would give the doc step's
    `env RUSTDOCFLAGS=... cargo doc` invocation a different
    `environment_digest` from the clippy and test steps' plain invocations,
    splitting one shared record into two and making each stale to the
    other -- a real-Cargo run of that exact three-step sequence measured
    this cleaning the whole dependency closure on every push instead of
    after the first.
    """
    source = os.environ if environment is None else environment
    keys = {
        key
        for key in source
        if key not in _EXCLUDED_ENVIRONMENT_KEYS
        and (
            key.startswith("CARGO_PROFILE_")
            or key.startswith("CARGO_BUILD_")
            or key.startswith("CARGO_TARGET_")
            or key.startswith("CARGO_UNSTABLE_")
            or key.startswith("CARGO_HOST_")
            or key.startswith("CARGO_ALIAS_")
            or key
            in {
                "CARGO",
                "CARGO_ENCODED_RUSTFLAGS",
                "CARGO_INCREMENTAL",
                "RUSTC",
                "RUSTC_BOOTSTRAP",
                "RUSTC_WORKSPACE_WRAPPER",
                "RUSTC_WRAPPER",
                "RUSTFLAGS",
                # Cargo folds it into every unit's metadata hash.
                "__CARGO_DEFAULT_LIB_METADATA",
            }
        )
    }
    values = {key: _sha256_bytes(str(source[key]).encode()) for key in sorted(keys)}
    return _sha256_bytes(
        json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    )


def _include_paths(include: object) -> list[str]:
    """The file paths a config's `include` value names, in Cargo's own forms.

    Cargo 1.97 stable accepts a list of strings (`include = ["a.toml"]`) or a
    list of tables (`include = [{ path = "a.toml" }]`, each optionally
    carrying `optional = true`) -- never a bare string, which Cargo itself
    rejects ("expected a list of strings or a list of tables"). An
    `optional` entry naming a file that does not exist is not an error for
    Cargo, and not one here either: the caller's own `is_file()` check
    already skips a missing path silently, exactly matching that semantic.
    """
    if not isinstance(include, list):
        return []
    paths: list[str] = []
    for entry in include:
        if isinstance(entry, str):
            paths.append(entry)
        elif isinstance(entry, dict) and isinstance(entry.get("path"), str):
            paths.append(entry["path"])
    return paths


def _feed_config_text(
    digest: "hashlib._Hash",
    marker: bytes,
    content: bytes,
    base: Path,
    seen: set[Path],
    source: str,
    forbidden_profile: str | None,
) -> None:
    """Hash `content` into `digest`, then recurse into its `include` value.

    Shared by a config file (whose own bytes are `content`) and an inline
    `--config` TOML argument (which has no file of its own, only `content`):
    both can carry `include`, resolved against `base` -- the including
    file's own directory, or the execution root for an inline argument,
    matching where Cargo resolves each. `source` is a human-readable label
    for error messages only (the file's path, or a description of the
    inline argument); it plays no part in the digest.

    A leading UTF-8 BOM is stripped before parsing: Cargo's own config
    parser accepts one, so a BOM-only difference from an otherwise
    byte-identical config must not stop this digest from following that
    config's own `include`. Any parse failure that remains fails closed by
    raising rather than returning as though the config had no `include`:
    Cargo's TOML grammar is looser than `tomllib`'s strict TOML 1.0 in
    several ways -- a trailing comma after an inline table's last element,
    an inline table split across lines, and the TOML 1.1 string escapes
    `\\e` and `\\xHH` are all accepted by Cargo's parser and rejected by
    `tomllib` -- so a config `tomllib` cannot parse can still be one Cargo
    parses and builds with, and silently stopping there would under-hash a
    config whose `include` this digest can no longer see, exactly the
    staleness this scheme exists to prevent. The pre-push hook surfaces the
    raised error through its identity-branch classification (a source
    identity failure, distinct from an ordinary compile failure), naming
    the offending file; it is not classified as an environment failure.
    """
    _feed_framed(digest, marker)
    _feed_framed(digest, content)
    text = content
    if text.startswith(b"\xef\xbb\xbf"):
        text = text[3:]
    try:
        data = tomllib.loads(text.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise BuildIdentityError(
            f"cannot parse cargo config as TOML ({source}): {error}; rewrite it in "
            "TOML 1.0 syntax (Cargo's own parser is looser -- a trailing comma after an "
            "inline table's last element, an inline table split across lines, and the "
            "TOML 1.1 string escapes \\e and \\xHH are not TOML 1.0) so its `include` "
            "directive, if any, can be followed"
        ) from error
    profiles = data.get("profile", {})
    if forbidden_profile is not None:
        if not isinstance(profiles, dict):
            raise BuildIdentityError(f"Cargo profile table is malformed in {source}")
        if forbidden_profile in profiles:
            raise BuildIdentityError(f"reserved Cargo profile {forbidden_profile} is defined in {source}")
    for entry in _include_paths(data.get("include")):
        included = (base / entry).resolve()
        if included.is_file():
            _feed_config_file(digest, b"include", included, seen, forbidden_profile)


def _feed_config_file(
    digest: "hashlib._Hash", marker: bytes, path: Path, seen: set[Path],
    forbidden_profile: str | None,
) -> None:
    """Hash `path` into `digest`, then recurse into its `include` directive.

    An edit confined to an included file changes the build without changing
    the including file's own bytes at all. `seen` guards a cycle (an
    included file naming its own includer, directly or through a chain) and
    also lets one file reached two ways (an explicit include of a file this
    walk would find anyway) contribute to the digest only once.
    """
    if path in seen:
        _feed_framed(digest, marker)
        _feed_framed(digest, b"seen:" + path.name.encode("utf-8", "surrogateescape"))
        return
    seen.add(path)
    try:
        content = path.read_bytes()
    except OSError as error:
        raise BuildIdentityError(f"cannot read cargo config {path}: {error}") from error
    _feed_config_text(digest, marker, content, path.parent, seen, str(path), forbidden_profile)


def cargo_config_digest(
    execution_root: Path,
    config_arguments: Sequence[str] = (),
    environment: Mapping[str, str] | None = None, *,
    forbidden_profile: str | None = None,
) -> str:
    """A digest of every Cargo configuration source that shapes this build.

    Cargo merges `.cargo/config.toml` and the legacy `.cargo/config` (Cargo
    itself prefers the extensionless file when both exist at one level, but
    this digest hashes whichever are present rather than picking one, so
    either changing is visible) from every directory between the execution
    root and the filesystem root, closer files overriding farther ones, plus
    `$CARGO_HOME/config.toml`/`$CARGO_HOME/config` and any `--config`
    argument on the command line, and follows each file's own `include`
    directive (stable since Cargo 1.97) recursively. The pre-push gate
    mirrors the stack's shared config two directories above the export, one
    `nested` level per layered stack config, outside the diffed repository
    entirely -- so no git diff of that repository can ever see a change
    there; a profile or rustflags edit at that level recompiles a
    dependency while every record naming it stays byte-identical, which is
    the gap this digest closes for that source. A config committed inside
    the package's own repository (an in-tree `.cargo/config.toml`) is a
    different case: a git diff of the repository would show that edit, and
    this digest also covers it at depth 0, but only as one input among the
    others above -- neither case makes the other irrelevant.

    Each directory config is framed by its depth from the execution root
    and its filename, never its absolute path: the pre-push gate exports
    each push to a fresh temporary directory, so a path-keyed digest would
    make a config file committed inside the repository itself look new on
    every push, reintroducing the exact whole-closure-every-push staleness
    this identity scheme exists to avoid. Depth is stable across exports
    with the same relative layout (a stack config one directory above an
    `export-N` sibling is depth 1 on every push) while still distinguishing
    a config at one level from a same-named, differently-positioned one.
    `$CARGO_HOME` does not move export to export, so its digest carries no
    path either, only its content. A `--config` argument naming an existing
    file is hashed by content; an inline directive (`key=value` or TOML)
    has no file to read, so its literal text is hashed instead. A relative
    `--config` path is resolved against the execution root, matching Cargo's
    own resolution (relative to its `cwd`), never this process's own working
    directory: the pre-push gate invokes this module from the checkout while
    passing `--command-cwd` for the export Cargo actually runs in, so the
    two can differ. Read and parse failures are surfaced rather than
    silently skipped: a config file this run cannot read, or cannot parse
    under its own TOML grammar (BOM aside), is a build input it cannot
    account for, and returning as though it had no `include` would under-
    hash it instead of reporting the gap.
    """
    digest = hashlib.sha256()
    seen: set[Path] = set()
    origin = _canonical(execution_root)
    directory = origin
    depth = 0
    while True:
        for name in (".cargo/config.toml", ".cargo/config"):
            path = directory / name
            if path.is_file():
                marker = b"dir:" + str(depth).encode("ascii") + b":" + name.encode("ascii")
                _feed_config_file(digest, marker, path, seen, forbidden_profile)
        parent = directory.parent
        if parent == directory:
            break
        directory = parent
        depth += 1
    home = cargo_home(environment, origin)
    for name in ("config.toml", "config"):
        path = home / name
        if path.is_file():
            _feed_config_file(digest, b"home:" + name.encode("ascii"), path, seen, forbidden_profile)
    for argument in config_arguments:
        text = str(argument)
        candidate = Path(text)
        if not candidate.is_absolute():
            candidate = origin / candidate
        if candidate.is_file():
            _feed_config_file(digest, b"arg-file", candidate, seen, forbidden_profile)
        else:
            # An inline `--config` value is TOML text with no file of its
            # own (`--config 'include=["x.toml"]'`, or a dotted key such as
            # `profile.dev.opt-level=3`); its `include`, if any, resolves
            # against the execution root, matching Cargo's own resolution
            # for a command-line `--config` value.
            _feed_config_text(
                digest,
                b"arg-inline",
                text.encode("utf-8"),
                origin,
                seen,
                f"inline --config argument {text!r}",
                forbidden_profile,
            )
    return digest.hexdigest()


def _config_text(data: dict[str, object]) -> str:
    """Serialize a cargo config TOML after selective overlay filtering."""

    def config_key(name: str) -> str:
        return json.dumps(name, ensure_ascii=False)

    def config_value(item: object) -> str:
        if isinstance(item, bool):
            return 'true' if item else 'false'
        if isinstance(item, (datetime, date, time)):
            return item.isoformat()
        if isinstance(item, (int, float)):
            return repr(item)
        if isinstance(item, str):
            return json.dumps(item, ensure_ascii=False)
        if isinstance(item, list):
            return '[' + ', '.join(config_value(entry) for entry in item) + ']'
        if isinstance(item, dict):
            return (
                '{' + ', '.join(f'{config_key(k)} = {config_value(v)}' for k, v in item.items()) + '}'
            )
        raise TypeError(f'unsupported TOML value type: {type(item).__name__}')

    def write_table(prefix: list[str], body: dict[str, object], lines: list[str]) -> None:
        scalars = {k: v for k, v in body.items() if not isinstance(v, dict)}
        if prefix and (scalars or not body):
            lines.append('[' + '.'.join(config_key(part) for part in prefix) + ']')
        lines.extend(f'{config_key(k)} = {config_value(v)}' for k, v in scalars.items())
        for name, child in body.items():
            if isinstance(child, dict):
                write_table([*prefix, name], child, lines)

    lines: list[str] = []
    write_table([], data, lines)
    return '\n'.join(lines) + '\n'


def cargo_config_without_patches(config: Path) -> str:
    """Render one Cargo config without its development source overrides.

    The returned config retains build and profile settings. Includes are
    refused because moving their relative paths would change which files Cargo
    reads; callers must supply a self-contained config.
    """
    try:
        raw = config.read_bytes()
        text = raw[3:] if raw.startswith(b'\xef\xbb\xbf') else raw
        data = tomllib.loads(text.decode('utf-8'))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise BuildIdentityError(f"cannot read Cargo configuration {config}: {error}") from error
    if 'include' in data:
        raise BuildIdentityError(f"Cargo configuration {config} has relative includes")
    data.pop('patch', None)
    return _config_text(data)


def _without_missing_patch_entries(
    config: Path, data: dict[str, object]
) -> tuple[dict[str, object], bool]:
    """Remove only path-only entries targeting empty exported gitlinks."""
    patch = data.get('patch')
    if not isinstance(patch, dict):
        return data, False
    config_dir = config.parent.parent
    gitmodules = config_dir / '.gitmodules'
    try:
        registered = {
            match.group(1).strip().replace('\\', '/')
            for line in gitmodules.read_text(encoding='utf-8').splitlines()
            if (match := re.match(r'^\s*path\s*=\s*(.+?)\s*$', line))
        }
    except (OSError, UnicodeError):
        return data, False
    if not registered:
        return data, False
    result = copy.deepcopy(data)
    result_patch = result.get('patch')
    if not isinstance(result_patch, dict):
        return data, False
    changed = False
    for source_name, source in list(result_patch.items()):
        if not isinstance(source, dict):
            continue
        source_changed = False
        for package, entry in list(source.items()):
            if not isinstance(entry, dict) or set(entry) != {'path'}:
                continue
            raw = entry.get('path')
            if not isinstance(raw, str):
                continue
            target = config_dir / raw
            if any(
                _is_empty_registered_ancestor(config_dir, target, path)
                for path in registered
            ):
                del source[package]
                source_changed = True
        if source_changed:
            changed = True
        if source_changed and not source:
            del result_patch[source_name]
    if changed and not result_patch:
        result.pop('patch', None)
    return result, changed


def _is_empty_registered_ancestor(config_dir: Path, target: Path, relative: str) -> bool:
    """Whether ``target`` lies below an empty registered gitlink directory."""
    ancestor = config_dir / relative
    try:
        target.resolve(strict=False).relative_to(ancestor.resolve())
    except ValueError:
        return False
    if not ancestor.is_dir():
        return False
    try:
        next(ancestor.iterdir())
    except StopIteration:
        return True
    except OSError:
        return False
    return False


def exported_cargo_config(root: Path) -> dict[str, object] | None:
    """The root `.cargo/config.toml` Cargo reads from an exported tree.

    Applies the strip of `overlay_stripped_configs` to the parsed file and
    returns the result. None when the config is absent, a link, unreadable,
    not TOML, or carries an `include`, since a tree whose Cargo input cannot
    be reproduced here is not comparable with another.
    """
    config = root / '.cargo' / 'config.toml'
    try:
        if config.is_symlink():
            return None
        raw = config.read_bytes()
        text = raw[3:] if raw.startswith(b'\xef\xbb\xbf') else raw
        data = tomllib.loads(text.decode('utf-8'))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    if 'include' in data:
        return None
    return _without_missing_patch_entries(config, data)[0]


def _same_toml(left: object, right: object) -> bool:
    """Whether two parsed TOML values have the same types and values at every depth.

    Python equality equates `True` with `1` and `4` with `4.0`, but Cargo
    can read such a pair differently: `debug = true` is `2` (full debuginfo)
    and `debug = 1` is limited, per the Cargo profiles reference. Tables
    compare by key set, so key order is free.
    """
    if type(left) is not type(right):
        return False
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same_toml(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(map(_same_toml, left, right))
    return left == right


def cargo_config_unchanged(base_root: Path, tip_root: Path) -> bool:
    """Whether Cargo reads one root config from both exported trees.

    A change that only adds, drops or edits `[patch]` entries the export
    strips (path-only entries under empty registered gitlinks), or that only
    reformats the file, leaves every Cargo invocation's input as it was. Any
    other difference, a value that changes only its TOML type included, and
    a side `exported_cargo_config` cannot judge, is a change: Cargo loads
    every surviving `[patch]` entry for every workspace.
    """
    base, tip = exported_cargo_config(base_root), exported_cargo_config(tip_root)
    return base is not None and tip is not None and _same_toml(base, tip)


@contextmanager
def overlay_stripped_configs(execution_root: Path) -> Iterator[None]:
    """Strip export-empty `[patch]` entries while preserving Cargo inputs.

    The Atlas pre-push gate exports a revision to a temporary tree whose
    submodule checkouts are empty directories (`read-tree` writes gitlink
    entries without cloning), while the root `.cargo/config.toml` overlay
    patches point inside those empty directories. Any cargo invocation with
    dependency resolution then fails to load the patched source even when the
    patched packages are unused. Only path-only entries under empty registered
    gitlinks are export artifacts; independent overrides and malformed entries
    remain visible to Cargo. Files with `include` directives, unparsable TOML,
    or no `[patch]` table are left untouched.
    """
    saved: list[tuple[Path, bytes]] = []
    body_error: BaseException | None = None
    try:
        directory = execution_root
        while True:
            for name in ('config.toml', 'config'):
                config = directory / '.cargo' / name
                if not config.is_file():
                    continue
                try:
                    raw = config.read_bytes()
                    text = raw[3:] if raw.startswith(b'\xef\xbb\xbf') else raw
                    data = tomllib.loads(text.decode('utf-8'))
                except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
                    continue
                if 'patch' not in data or 'include' in data:
                    continue
                data, changed = _without_missing_patch_entries(config, data)
                if not changed:
                    continue
                stripped = _config_text(data).encode('utf-8')
                if stripped == raw:
                    continue
                saved.append((config, raw))
                config.write_bytes(stripped)
            parent = directory.parent
            if parent == directory:
                break
            directory = parent
        yield
    except BaseException as error:
        body_error = error
    finally:
        restore_errors: list[BuildIdentityError] = []
        for config, raw in reversed(saved):
            try:
                config.write_bytes(raw)
            except OSError as error:
                failure = BuildIdentityError(f"cannot restore Cargo configuration {config}")
                failure.__cause__ = error
                restore_errors.append(failure)
        if restore_errors:
            if body_error is None:
                raise BuildIdentityError(
                    "cannot restore one or more Cargo configurations"
                ) from ExceptionGroup("Cargo configuration restoration failed", restore_errors)
            raise BaseExceptionGroup(
                "Cargo operation and configuration restoration failed",
                [body_error, *restore_errors],
            )
        if body_error is not None:
            raise body_error
