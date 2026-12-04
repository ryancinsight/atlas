"""Discover and hash Cargo artifacts for source identity records."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Iterable, Sequence

from atlas_build_lease import BuildIdentityError
from atlas_build_snapshot import _cargo_metadata
from atlas_build_source import _canonical, _is_within

ARTIFACT_SUFFIXES = frozenset(
    {
        ".a",
        ".d",
        ".dll",
        ".dylib",
        ".exe",
        ".json",
        ".lib",
        ".pdb",
        ".rlib",
        ".rmeta",
        ".so",
        ".wasm",
    }
)
# A live 20-file moirai-utils census took 16.5383022 s; three charges are 49.6149066 s.
ARTIFACT_CENSUS_SECONDS = 60.0
_ArtifactState = tuple[int, int, int, int, int]
ArtifactObservation = tuple[str, _ArtifactState]


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _FileBasicInfo(ctypes.Structure):
        _fields_ = (
            ("creation_time", ctypes.c_longlong),
            ("last_access_time", ctypes.c_longlong),
            ("last_write_time", ctypes.c_longlong),
            ("change_time", ctypes.c_longlong),
            ("file_attributes", wintypes.DWORD),
        )

    class _ByHandleFileInfo(ctypes.Structure):
        _fields_ = (
            ("file_attributes", wintypes.DWORD),
            ("creation_time", wintypes.FILETIME),
            ("last_access_time", wintypes.FILETIME),
            ("last_write_time", wintypes.FILETIME),
            ("volume_serial_number", wintypes.DWORD),
            ("file_size_high", wintypes.DWORD),
            ("file_size_low", wintypes.DWORD),
            ("number_of_links", wintypes.DWORD),
            ("file_index_high", wintypes.DWORD),
            ("file_index_low", wintypes.DWORD),
        )

    _FILE_READ_ATTRIBUTES = 0x0080
    _FILE_SHARE_ALL = 0x0001 | 0x0002 | 0x0004
    _OPEN_EXISTING = 3
    _FILE_BASIC_INFO_CLASS = 0
    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _KERNEL32.CreateFileW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    _KERNEL32.CreateFileW.restype = wintypes.HANDLE
    _KERNEL32.GetFileInformationByHandle.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(_ByHandleFileInfo),
    )
    _KERNEL32.GetFileInformationByHandle.restype = wintypes.BOOL
    _KERNEL32.GetFileInformationByHandleEx.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    )
    _KERNEL32.GetFileInformationByHandleEx.restype = wintypes.BOOL
    _KERNEL32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _KERNEL32.CloseHandle.restype = wintypes.BOOL


def _windows_artifact_state(path: Path) -> _ArtifactState:
    """Read stable file identity and Windows change time from one handle."""
    handle = _KERNEL32.CreateFileW(
        str(path),
        _FILE_READ_ATTRIBUTES,
        _FILE_SHARE_ALL,
        None,
        _OPEN_EXISTING,
        0,
        None,
    )
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        basic = _FileBasicInfo()
        identity = _ByHandleFileInfo()
        if not _KERNEL32.GetFileInformationByHandle(handle, ctypes.byref(identity)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not _KERNEL32.GetFileInformationByHandleEx(
            handle,
            _FILE_BASIC_INFO_CLASS,
            ctypes.byref(basic),
            ctypes.sizeof(basic),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        file_id = (identity.file_index_high << 32) | identity.file_index_low
        file_size = (identity.file_size_high << 32) | identity.file_size_low
        write_time = (
            identity.last_write_time.dwHighDateTime << 32
        ) | identity.last_write_time.dwLowDateTime
        return (
            identity.volume_serial_number,
            file_id,
            file_size,
            write_time,
            basic.change_time,
        )
    finally:
        _KERNEL32.CloseHandle(handle)


def _artifact_state(path: Path) -> _ArtifactState:
    try:
        # Windows exposes creation, not mutation, through `st_ctime_ns`.
        # FILE_BASIC_INFO.ChangeTime detects same-inode, preserved-mtime writes.
        if os.name == "nt":
            return _windows_artifact_state(path)
        state = path.stat()
    except OSError as error:
        raise BuildIdentityError(f"cannot inspect artifact {path}: {error}") from error
    return (state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns, state.st_ctime_ns)


def _file_digest(path: Path, deadline_ns: int | None = None) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                if deadline_ns is not None and time.monotonic_ns() >= deadline_ns:
                    raise BuildIdentityError("artifact census did not converge before its deadline")
                digest.update(chunk)
    except OSError as error:
        raise BuildIdentityError(f"cannot hash artifact {path}: {error}") from error
    return digest.hexdigest()


def validate_artifact_paths(target_dir: Path, paths: Sequence[Path]) -> tuple[Path, ...]:
    canonical_target = _canonical(target_dir)
    selected: set[Path] = set()
    for path in paths:
        resolved = _canonical(path)
        try:
            resolved.relative_to(canonical_target)
        except ValueError as error:
            raise BuildIdentityError(f"artifact is outside the shared target: {resolved}") from error
        selected.add(resolved)
    return tuple(sorted(selected))


def artifact_identity(
    root: Path,
    target_dir: Path,
    package: str,
    profile: str,
    paths: Sequence[Path],
    target: str = "host",
    manifest: Path | None = None,
    metadata_cwd: Path | None = None,
    related_packages: Sequence[str] = (),
    owners: dict[str, frozenset[str]] | None = None,
    deadline_ns: int | None = None,
) -> dict[str, object]:
    _canonical(root, strict=True)
    target_dir = _canonical(target_dir)
    selected = set(validate_artifact_paths(target_dir, paths))

    if not selected:
        return artifact_identities(
            root,
            target_dir,
            {package: related_packages},
            profile,
            target,
            manifest,
            metadata_cwd,
            owners,
            deadline_ns=deadline_ns,
        )[package]

    relative = []
    for path in selected:
        try:
            relative.append(path.relative_to(target_dir).as_posix())
        except ValueError as error:
            raise BuildIdentityError(f"artifact is outside the shared target: {path}") from error
    return recorded_artifact_identity(target_dir, relative)


def artifact_identities(
    root: Path,
    target_dir: Path,
    packages: dict[str, Sequence[str]],
    profile: str,
    target: str = "host",
    manifest: Path | None = None,
    metadata_cwd: Path | None = None,
    owners: dict[str, frozenset[str]] | None = None, *, deadline_ns: int | None = None,
    listed: dict[str, Iterable[str]] | None = None,
    census_files: dict[str, tuple[str, _ArtifactState]] | None = None,
) -> dict[str, dict[str, object]]:
    """Prove stable artifact closures before returning their shared census.

    A package in `listed` (its record matched) lists again only the units
    that record listed, so a unit another stage or a peer left is not vouched for.
    """

    _canonical(root, strict=True)
    target_dir = _canonical(target_dir)
    if not packages:
        return {}
    if deadline_ns is None:
        deadline_ns = time.monotonic_ns() + int(ARTIFACT_CENSUS_SECONDS * 1_000_000_000)
    if owners is None:
        if manifest is None:
            owners = {package: frozenset({_normalize_stem(package)}) for package in packages}
        else:
            owners = _workspace_artifact_owners(manifest, metadata_cwd)
    required: set[Path] | None = None
    previous: tuple[
        dict[str, set[Path]], dict[Path, str], dict[Path, _ArtifactState]
    ] | None = None
    requested = frozenset(
        owner for package, related in packages.items() for owner in (package, *related)
    )
    while True:
        if time.monotonic_ns() >= deadline_ns:
            raise BuildIdentityError("artifact census did not converge before its deadline")
        try:
            by_owner = _discover_artifacts_by_owner(
                target_dir, profile, target, owners, requested
            )
        except OSError as error:
            raise BuildIdentityError(f"cannot enumerate artifacts in {target_dir}: {error}") from error
        selected = {
            package: _listed_units(
                set().union(*(by_owner.get(owner, set()) for owner in {package, *related})),
                target_dir,
                listed[package] if listed and package in listed else None,
            )
            for package, related in packages.items()
        }
        missing = [package for package, paths in selected.items() if not paths]
        if missing:
            names = ", ".join(sorted(missing))
            raise BuildIdentityError(f"no artifact found for {names} in {target_dir / profile}")
        paths = set(validate_artifact_paths(
            target_dir, tuple(set().union(*(values for values in selected.values())))
        ))
        observed = {path for path in paths if not _optional_diagnostic(path, target_dir)}
        if required is None:
            required = observed
        else:
            retired = required - observed
            if retired:
                raise BuildIdentityError(f"required artifact disappeared: {min(retired)}")
            added = observed - required
            if added:
                raise BuildIdentityError(f"artifact appeared after the first census: {min(added)}")
        digests: dict[Path, str] = {}
        states: dict[Path, _ArtifactState] = {}
        restart = False
        for path in sorted(paths):
            try:
                before = _artifact_state(path)
                digests[path] = _file_digest(path, deadline_ns)
                after = _artifact_state(path)
            except BuildIdentityError as error:
                retired_diagnostic = _optional_diagnostic(path, target_dir)
                if isinstance(error.__cause__, FileNotFoundError):
                    restart = True
                    break
                raise
            if before != after:
                restart = True
                break
            states[path] = after
        if restart:
            continue
        snapshot = (selected, digests, states)
        if snapshot == previous:
            if time.monotonic_ns() >= deadline_ns:
                raise BuildIdentityError("artifact census did not converge before its deadline")
            if census_files is not None:
                census_files.update(
                    {
                        path.relative_to(target_dir).as_posix(): (digest, states[path])
                        for path, digest in digests.items()
                    }
                )
            return {package: _identity_from_digests(target_dir, values, digests) for package, values in selected.items()}
        previous = snapshot


def _identity_from_digests(target_dir: Path, paths: set[Path], digests: dict[Path, str]) -> dict[str, object]:
    files = {path.relative_to(target_dir).as_posix(): digests[path] for path in sorted(paths)}
    return {"files": files, "digest": artifact_digest(files)}


def _optional_diagnostic(path: Path, target_dir: Path) -> bool:
    """Whether Cargo may retire this lazily-created diagnostic cache."""
    parts = path.relative_to(target_dir).parts
    # Cargo 1.97 lazily creates and retires OutputOptions caches:
    # https://github.com/rust-lang/cargo/blob/rust-1.97.0/src/cargo/core/compiler/mod.rs#L2021-L2050
    # Fingerprint `output-*` mapping: https://github.com/rust-lang/cargo/blob/rust-1.97.0/src/cargo/core/compiler/build_runner/compilation_files.rs#L340-L346
    return ".fingerprint" in parts and len(parts) == parts.index(".fingerprint") + 3 and path.name.startswith("output-")


def _recorded_artifact_paths(
    target_dir: Path,
    relative_paths: Iterable[str],
) -> Iterable[tuple[str, Path]]:
    """Yield validated recorded paths inside the shared target."""
    target_dir = _canonical(target_dir)
    for relative in sorted(set(relative_paths)):
        path = target_dir / relative
        if not _is_within(_canonical(path), target_dir):
            raise BuildIdentityError(f"artifact is outside the shared target: {path}")
        yield relative, path


def recorded_artifact_identity(target_dir: Path, relative_paths: Iterable[str]) -> dict[str, object]:
    """Hash exactly the named artifacts, refusing a missing or unreadable file."""
    files = {
        relative: _file_digest(path)
        for relative, path in _recorded_artifact_paths(target_dir, relative_paths)
    }
    return {"files": files, "digest": artifact_digest(files)}


def available_recorded_artifact_identity(
    target_dir: Path,
    relative_paths: Iterable[str],
    observed: dict[str, ArtifactObservation] | None = None,
) -> dict[str, object]:
    """Hash each named artifact still present, refusing every other read error."""
    files = {}
    cache = {} if observed is None else observed
    for relative, path in _recorded_artifact_paths(target_dir, relative_paths):
        cached = cache.get(relative)
        if cached is not None:
            try:
                unchanged = _artifact_state(path) == cached[1]
            except BuildIdentityError:
                unchanged = False
            if unchanged:
                files[relative] = cached[0]
                continue
        try:
            before = _artifact_state(path)
            digest = _file_digest(path)
            after = _artifact_state(path)
        except BuildIdentityError as error:
            if isinstance(error.__cause__, FileNotFoundError):
                continue
            raise
        if before != after:
            raise BuildIdentityError(f"artifact changed while hashing: {path}")
        cache[relative] = (digest, after)
        files[relative] = digest
    return {"files": files, "digest": artifact_digest(files)}


def changed_packages(
    recorded: dict[str, str],
    current: dict[str, str],
    manifest: Path,
    metadata_cwd: Path | None,
    packages: Sequence[str],
    owners: dict[str, frozenset[str]] | None = None,
    *,
    include_missing: bool = True,
) -> set[str] | None:
    """The packages owning the artifact files whose digests changed.

    Missing recorded files count by default; `include_missing=False` limits
    the result to files still present with changed bytes. None means a changed
    file cannot be attributed to exactly one of `packages`; the caller then
    cleans them all. `owners` is the workspace's artifact stems when the
    caller has read them already (`artifact_owners`).
    """
    changed = [
        relative
        for relative, digest in recorded.items()
        if (include_missing or relative in current) and current.get(relative) != digest
    ]
    if owners is None:
        owners = _workspace_artifact_owners(manifest, metadata_cwd)
    owners = {name: stems for name, stems in owners.items() if name in packages}
    names: set[str] = set()
    for relative in changed:
        owner = artifact_package(relative, owners)
        if owner is None:
            return None
        names.add(owner)
    return names


def missing_only_packages(
    recorded: dict[str, str],
    current: dict[str, str],
    manifest: Path,
    metadata_cwd: Path | None,
    packages: Sequence[str],
    owners: dict[str, frozenset[str]] | None = None,
) -> set[str] | None:
    """Owners whose recorded files are absent but whose remaining bytes match."""
    every = changed_packages(
        recorded, current, manifest, metadata_cwd, packages, owners
    )
    changed = changed_packages(
        recorded,
        current,
        manifest,
        metadata_cwd,
        packages,
        owners,
        include_missing=False,
    )
    if every is None or changed is None:
        return None
    return every - changed


def _listed_units(paths: set[Path], target_dir: Path, names: Iterable[str] | None) -> set[Path]:
    """The files of the units that hold one of the recorded `names`."""
    if names is None:
        return paths
    units = {_unit_hash(name.split("/")) for name in names}
    return {path for path in paths if _unit_hash(path.relative_to(target_dir).parts) in units}


def _unit_directory(parts: Sequence[str]) -> str | None:
    """The `.fingerprint` or `build` directory a path lies in, or None for a `deps` file."""
    for marker in (".fingerprint", "build"):
        if marker in parts[:-1]:
            return parts[parts.index(marker) + 1]
    return None


def _unit_hash(parts: Sequence[str]) -> str:
    """The metadata hash a path's unit carries: its fingerprint or build directory, or its output name."""
    name = _unit_directory(parts) or parts[-1].split(".", 1)[0]
    return name.rsplit("-", 1)[-1]


def prune_plan(
    target_dir: Path,
    profile: str,
    target: str,
    owners: dict[str, frozenset[str]],
    packages: frozenset[str],
    records: Sequence[tuple[dict[str, str], dict[str, str]]],
) -> dict[str, list[Path]]:
    """Per package, the unit paths whose bytes no record vouches for.

    A unit (the fingerprint directory, build directory and `deps` outputs
    carrying one metadata hash) is kept only when every file it holds is listed and
    matches in some record, as `(recorded, current)` digests. Cargo rebuilds
    a unit whose files are gone and dirties its dependents.
    """
    target_dir = _canonical(target_dir)
    sound = {r for recorded, current in records for r, d in recorded.items() if current.get(r) == d}
    found = _discover_artifacts_by_owner(target_dir, profile, target, owners, packages)
    removed = {_unit_hash(r.split("/")) for recorded, _ in records for r in recorded if r not in sound}
    for paths in found.values():
        for path in paths:
            if path.relative_to(target_dir).as_posix() not in sound:
                removed.add(_unit_hash(path.relative_to(target_dir).parts))
    doomed: dict[str, set[Path]] = {owner: set() for owner in packages}
    for owner in packages:
        for path in found.get(owner, set()):
            parts = path.relative_to(target_dir).parts
            if _unit_hash(parts) in removed:
                unit = _unit_directory(parts)
                doomed[owner].add(target_dir.joinpath(*parts[: parts.index(unit) + 1]) if unit else path)
    return {owner: sorted(values) for owner, values in doomed.items()}


def prune_units(doomed: Sequence[Path]) -> None:
    """Remove the paths `prune_plan` named; a missing one is already gone."""
    for path in doomed:
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as error:
            raise BuildIdentityError(f"cannot remove stale unit {path}: {error}") from error


def artifact_owners(manifest: Path, metadata_cwd: Path | None = None) -> dict[str, frozenset[str]]:
    """Each package's artifact stems, read once for several attributions."""
    return _workspace_artifact_owners(manifest, metadata_cwd)


def artifact_package(relative: str, owners: dict[str, frozenset[str]]) -> str | None:
    """The one package in `owners` that a recorded artifact path belongs to, or None."""
    return _artifact_package(relative, _artifact_owners_by_stem(owners))


def _artifact_package(
    relative: str, owners_by_stem: dict[str, frozenset[str]]
) -> str | None:
    """The package for an artifact path, using a previously built owner index."""
    parts = relative.split("/")
    # `<profile>/deps/<file>` names the file; `.../.fingerprint/<unit>/<file>`
    # and `<profile>/build/<unit>/<file>` the unit, since every build
    # script's files are `build_script_build-*`, whatever its package.
    unit = _unit_directory(parts) or parts[-1]
    return _artifact_owner(unit, owners_by_stem)


# Recorded in place of a digest when a dependency file never read the same
# twice in a row: it compares unequal to any real digest, so the next run
# cleans that file's package, never the whole closure.
UNVERIFIED = "unverified"
# A dependency file another reader's Cargo is rewriting refuses reads on
# Windows, or changes under them, while rustc writes it; one second outlasts
# a rewrite of the artifacts a gate step reads.
SETTLE_SECONDS = 1.0
_SETTLE_INTERVAL = 0.02


def settled_digest(path: Path, deadline_ns: int) -> str | None:
    """The file's digest once two consecutive reads agree.

    Reads repeat until two in a row succeed with one digest and the file's
    size and modification time unchanged across both, or until `deadline_ns`
    (monotonic) passes after at least two attempts. Returns `UNVERIFIED`
    when reads succeeded but never agreed, and None when none succeeded.
    """
    previous = None
    read = False
    attempts = 0
    while True:
        attempts += 1
        try:
            before = path.stat()
            digest = _file_digest(path)
            after = path.stat()
        except (OSError, BuildIdentityError):
            current = None
        else:
            read = True
            state = (before.st_size, before.st_mtime_ns)
            current = (digest, state) if state == (after.st_size, after.st_mtime_ns) else None
        if current is not None and current == previous:
            return current[0]
        settling = current is not None and previous is None
        previous = current
        if attempts >= 2 and time.monotonic_ns() >= deadline_ns:
            return UNVERIFIED if read else None
        if not settling:
            # The first good read is confirmed at once; anything else waits.
            time.sleep(_SETTLE_INTERVAL)


def shared_artifact_identity(
    target_dir: Path,
    package: str,
    profile: str,
    target: str,
    manifest: Path,
    metadata_cwd: Path,
    exclusive_packages: Iterable[str],
    shared_packages: frozenset[str] | set[str],
    named: dict[str, str],
    owners: dict[str, frozenset[str]],
    settled: dict[str, str],
    deadline_ns: int,
    exclusive_artifact: dict[str, object] | None = None,
    census_files: dict[str, tuple[str, _ArtifactState]] | None = None,
) -> dict[str, object]:
    """A run's record of `package`'s artifacts when it held some path packages shared.

    Peers read, and their Cargo may rewrite, every path package the run holds
    shared, so those are found by the names a record lists (`named`, with the
    digests read before the command), never by discovery, and each is hashed
    again once two reads agree: the command rebuilt them in place (a fresh
    export has fresh mtimes, and rustc embeds its path in the bytes). A file
    that never settles is recorded unverified, and one that cannot be read at
    all keeps its digest read before the command. Only the path packages held
    exclusive are discovered afresh, and their recorded names are dropped, so a
    name their rebuild retired is not kept. `settled` memoizes each file's
    digest across the run's packages; each file gets up to SETTLE_SECONDS, never
    past `deadline_ns`, and at least two reads are always attempted.
    """
    own = exclusive_artifact
    if own is None:
        own = recorded_artifact_identity(
            target_dir,
            [
                path.relative_to(target_dir).as_posix()
                for path in discover_artifacts(
                    target_dir,
                    package,
                    profile,
                    target,
                    manifest,
                    metadata_cwd,
                    tuple(sorted(exclusive_packages)),
                    owners,
                )
            ],
        )
    files = {}
    owners_by_stem = _artifact_owners_by_stem(owners)
    for relative, verified in named.items():
        if _artifact_package(relative, owners_by_stem) not in shared_packages:
            continue
        if relative not in settled:
            path = target_dir / relative
            census = census_files.get(relative) if census_files is not None else None
            if census is not None:
                try:
                    unchanged = _artifact_state(path) == census[1]
                except BuildIdentityError:
                    unchanged = False
                if unchanged:
                    settled[relative] = census[0]
            if relative not in settled:
                budget = min(
                    time.monotonic_ns() + int(SETTLE_SECONDS * 1_000_000_000),
                    deadline_ns,
                )
                digest = settled_digest(path, budget)
                settled[relative] = verified if digest is None else digest
        files[relative] = settled[relative]
    files.update(own["files"])
    return {"files": files, "digest": artifact_digest(files)}


def artifact_digest(files: dict[str, str]) -> str:
    return hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _normalize_stem(value: str) -> str:
    return value.replace("-", "_")


def _workspace_artifact_owners(
    manifest: Path, metadata_cwd: Path | None = None
) -> dict[str, frozenset[str]]:
    metadata = _cargo_metadata(manifest, metadata_cwd, no_deps=False)
    return metadata_artifact_owners(metadata, manifest)


def metadata_artifact_owners(
    metadata: dict[str, object], manifest: Path
) -> dict[str, frozenset[str]]:
    """Each package's artifact stems, from a `cargo metadata` value already read."""
    try:
        owners: dict[str, frozenset[str]] = {}
        for package in metadata["packages"]:
            name = str(package["name"])
            stems = {_normalize_stem(name)}
            for target in package.get("targets", []):
                target_name = target.get("name")
                if isinstance(target_name, str) and target_name:
                    stems.add(_normalize_stem(target_name))
            owners[name] = frozenset(stems)
    except (KeyError, TypeError) as error:
        raise BuildIdentityError(
            f"malformed cargo metadata for {manifest}"
        ) from error
    if not owners:
        raise BuildIdentityError(f"cargo metadata contains no packages for {manifest}")
    return owners


# Cargo writes a 16-digit metadata hash; any hex suffix is accepted so the
# fixture names (`demo-111`) and real ones are read alike.
_METADATA_HASH = re.compile(r"-[0-9a-f]+$")


def _artifact_owners_by_stem(
    owners: dict[str, frozenset[str]],
) -> dict[str, frozenset[str]]:
    """Index every target stem by all packages that declare it."""
    by_stem: dict[str, set[str]] = {}
    for owner, stems in owners.items():
        for stem in stems:
            by_stem.setdefault(stem, set()).add(owner)
    return {stem: frozenset(packages) for stem, packages in by_stem.items()}


def _artifact_owner(
    filename: str, owners_by_stem: dict[str, frozenset[str]]
) -> str | None:
    """The package whose target the artifact names exactly.

    Cargo names an artifact `<target>-<hex metadata hash>` (a library
    file adds `lib` and an extension), so the name before the hash is the
    target, compared whole. A prefix match let `mnemosyne_build_util-<h>`
    belong to both `mnemosyne-build-util` and `mnemosyne-memory` (whose
    library is `mnemosyne`), and an artifact claimed twice was claimed by
    none: a real mnemosyne gate found no artifact and refused the push.
    """
    base = _METADATA_HASH.sub("", filename.split(".", 1)[0])
    names = {_normalize_stem(base)}
    if base.startswith("lib"):
        names.add(_normalize_stem(base[3:]))
    matches = set().union(*(owners_by_stem.get(name, ()) for name in names))
    return next(iter(matches)) if len(matches) == 1 else None


def discover_artifacts(
    target_dir: Path,
    package: str,
    profile: str,
    target: str = "host",
    manifest: Path | None = None,
    metadata_cwd: Path | None = None,
    related_packages: Sequence[str] = (),
    owners: dict[str, frozenset[str]] | None = None,
) -> tuple[Path, ...]:
    target_dir = _canonical(target_dir)
    if owners is None:
        owners = (
            _workspace_artifact_owners(manifest, metadata_cwd)
            if manifest is not None
            else {package: frozenset({_normalize_stem(package)})}
        )
    requested_packages = {package, *related_packages}
    by_owner = _discover_artifacts_by_owner(
        target_dir, profile, target, owners, frozenset(requested_packages)
    )
    return tuple(
        sorted(set().union(*(by_owner.get(owner, set()) for owner in requested_packages)))
    )


def _discover_artifacts_by_owner(
    target_dir: Path,
    profile: str,
    target: str,
    owners: dict[str, frozenset[str]],
    requested: frozenset[str],
) -> dict[str, set[Path]]:
    """Enumerate one target directory once and group every artifact by package."""

    selected: dict[str, set[Path]] = {}
    owners_by_stem = _artifact_owners_by_stem(owners)
    dep_dirs = [target_dir / profile / "deps"]
    if target != "host":
        dep_dirs.append(target_dir / target / profile / "deps")
    for deps in dep_dirs:
        if not deps.is_dir():
            continue
        for path in deps.iterdir():
            if path.suffix and path.suffix not in ARTIFACT_SUFFIXES:
                continue
            owner = _artifact_owner(path.name, owners_by_stem)
            if owner in requested and path.is_file():
                selected.setdefault(owner, set()).add(path.resolve())
    # Every file of a build unit: the compile unit's executable and dep-info,
    # the run unit's `output` (read by `atlas_build_dep_info`), `out/`,
    # `root-output`, `stderr` and timestamp. A peer's recompile or rerun
    # rewrites those while the fingerprint files stay equal.
    build_dirs = [target_dir / profile / "build"]
    if target != "host":
        build_dirs.append(target_dir / target / profile / "build")
    for builds in build_dirs:
        if not builds.is_dir():
            continue
        for directory in builds.iterdir():
            owner = _artifact_owner(directory.name, owners_by_stem)
            if owner in requested and directory.is_dir():
                selected.setdefault(owner, set()).update(
                    path.resolve() for path in directory.rglob("*") if path.is_file()
                )

    fingerprint_dirs = [
        target_dir / profile / ".fingerprint",
        target_dir / ".fingerprint",
    ]
    if target != "host":
        fingerprint_dirs.append(target_dir / target / profile / ".fingerprint")
    for fingerprints in fingerprint_dirs:
        if not fingerprints.is_dir():
            continue
        for directory in fingerprints.iterdir():
            owner = _artifact_owner(directory.name, owners_by_stem)
            if owner in requested and directory.is_dir():
                selected.setdefault(owner, set()).update(
                    path.resolve() for path in directory.rglob("*") if path.is_file()
                )
    return selected
