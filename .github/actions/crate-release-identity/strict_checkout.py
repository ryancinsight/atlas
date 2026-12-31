"""Strict release-input identity for a dedicated, otherwise empty Git clone."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import re
import stat
import subprocess
import unicodedata

_SHA = re.compile(r"[0-9a-f]{40}\Z")
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", "CLOCK$", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}
_OVERRIDE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
             "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
             "GIT_QUARANTINE_PATH", "GIT_REPLACE_REF_BASE", "GIT_CEILING_DIRECTORIES")


def _portable_key(value):
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())


def _unsafe_part(part):
    # Format controls are ignored by some HFS names; tilde short names can
    # alias unrelated NTFS entries. Qualification uses a conservative subset.
    if (part in ("", ".", "..") or any(ch in part for ch in '<>:"\\|?*~')
            or any(ord(ch) < 32 or unicodedata.category(ch) == "Cf"
                   or ord(ch) == 0x034F or 0xFE00 <= ord(ch) <= 0xFE0F
                   or 0xE0100 <= ord(ch) <= 0xE01EF for ch in part)
            or part[-1] in (" ", ".")):
        return True
    # Compatibility fold includes Win32's superscript COM¹/LPT² device names.
    compatible = unicodedata.normalize("NFKC", part)
    stem = compatible.split(".", 1)[0].rstrip(" .").upper()
    return stem in _RESERVED or compatible.casefold() == ".git"


def validate_portable_paths(paths):
    """Reject file/directory and case/normalization aliases before extraction."""
    prefixes = {}
    for path in paths:
        parts = path.split("/")
        if any(_unsafe_part(part) for part in parts):
            raise ValueError("unsafe release path")
        for length in range(1, len(parts) + 1):
            original = "/".join(parts[:length])
            key = _portable_key(original)
            is_file = length == len(parts)
            previous = prefixes.get(key)
            if previous is not None and (previous != (original, is_file) or is_file):
                raise ValueError("colliding release path prefixes")
            prefixes[key] = original, is_file


def _ordinary(info, directory):
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return not reparse and (stat.S_ISDIR(info.st_mode) if directory else
                            stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def _git(root, *args):
    return subprocess.run(["git", "--no-replace-objects", "--no-optional-locks",
                           "-c", "core.fsmonitor=false", "-C", str(root), *args],
                          capture_output=True, check=True, timeout=60,
                          env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}).stdout


def _records(root, args, *, index=False):
    entries = {}
    for record in filter(None, _git(root, *args).split(b"\0")):
        header, path = record.split(b"\t", 1)
        mode, middle, trailing = header.decode("ascii").split()
        oid = middle if index else trailing
        if (mode not in ("100644", "100755") or not _SHA.fullmatch(oid)
                or (trailing != "0" if index else middle != "blob")):
            raise ValueError("release tree/index has a nonregular or conflicted entry")
        name = path.decode("utf-8")
        if name in entries:
            raise ValueError("duplicate release tree/index path")
        entries[name] = (mode, oid)
    validate_portable_paths(entries)
    return entries


@contextmanager
def _windows_handle(path, directory):
    """Open a Win32 object without following its final reparse point.

    Keep ancestor handles alive without delete sharing while reading the leaf.
    Failure to obtain or inspect a handle fails qualification, not open fallback.
    """
    import ctypes
    from ctypes import wintypes

    class AttributeTag(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    create = api.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    inspect = api.GetFileInformationByHandleEx
    inspect.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    inspect.restype = wintypes.BOOL
    close = api.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    flags = 0x00200000 | (0x02000000 if directory else 0)  # OPEN_REPARSE_POINT | BACKUP_SEMANTICS
    handle = create(str(path), 0x80000000, 3, None, 3, flags, None)  # READ, share read/write, OPEN_EXISTING
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        tag = AttributeTag()
        if not inspect(handle, 9, ctypes.byref(tag), ctypes.sizeof(tag)):  # FileAttributeTagInfo
            raise ctypes.WinError(ctypes.get_last_error())
        if tag.attributes & 0x400 or bool(tag.attributes & 0x10) != directory:
            raise ValueError("release path contains a reparse point or wrong file kind")
        yield handle
    finally:
        close(handle)


@contextmanager
def _safe_directory(root, parts):
    # Each ancestor is opened without following aliases. POSIX holds directory
    # descriptors; Windows holds non-delete-shared directory handles.
    with ExitStack() as stack:
        if os.name == "nt":
            current = root
            stack.enter_context(_windows_handle(current, True))
            for part in parts:
                current /= part
                stack.enter_context(_windows_handle(current, True))
            yield current
        else:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            parent = os.open(root, flags)
            stack.callback(os.close, parent)
            for part in parts:
                parent = os.open(part, flags, dir_fd=parent)
                stack.callback(os.close, parent)
            yield parent


@contextmanager
def _safe_file(root, relative):
    parts = relative.split("/")
    with _safe_directory(root, parts[:-1]) as parent:
        if os.name == "nt":
            import msvcrt
            # Duplicate the checked handle for Python's file descriptor; its
            # context retains the original handle until the read completes.
            import ctypes
            from ctypes import wintypes
            api = ctypes.WinDLL("kernel32", use_last_error=True)
            process = api.GetCurrentProcess
            process.restype = wintypes.HANDLE
            duplicate = api.DuplicateHandle
            duplicate.argtypes = (wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE,
                                  ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
                                  wintypes.BOOL, wintypes.DWORD)
            duplicate.restype = wintypes.BOOL
            path = parent / parts[-1]
            with _windows_handle(path, False) as handle:
                copy = wintypes.HANDLE()
                if not duplicate(process(), handle, process(), ctypes.byref(copy), 0, False, 2):
                    raise ctypes.WinError(ctypes.get_last_error())
                try:
                    fd = msvcrt.open_osfhandle(copy.value, os.O_RDONLY | os.O_BINARY)
                except OSError:
                    close = api.CloseHandle
                    close.argtypes = (wintypes.HANDLE,)
                    close(copy)
                    raise
                with os.fdopen(fd, "rb") as source:
                    yield source
        else:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open(parts[-1], flags, dir_fd=parent)
            with os.fdopen(fd, "rb") as source:
                yield source


def _entry_metadata(entry, path, *, windows):
    # Win32 DirEntry.stat can report zero inode/device/link-count even for
    # ordinary files. With the ancestor handle held, use the actual no-follow
    # pathname stat; the checked file handle is compared before any bytes read.
    if windows:
        return os.stat(path, follow_symlinks=False)
    return entry.stat(follow_symlinks=False)


def _layout(root, files):
    # Unknown/ignored paths are rejected before reading any file or descending
    # into any unrecognized directory; do not print potentially sensitive names.
    directories = {parent.as_posix() for path in files
                   for parent in Path(path).parents if parent.as_posix() != "."}
    pending = [""]
    found = {}
    while pending:
        prefix = pending.pop()
        with _safe_directory(root, prefix.rstrip("/").split("/") if prefix else ()) as directory, \
                os.scandir(directory) as listing:
            for entry in listing:
                path = prefix + entry.name
                if not prefix and entry.name == ".git":
                    if not _ordinary(_entry_metadata(entry, root / path, windows=os.name == "nt"), True):
                        raise ValueError("release checkout is not an independent Git directory")
                    continue
                if path not in files and path not in directories:
                    raise ValueError("unexpected ignored, untracked or aliased release input")
                info = _entry_metadata(entry, root / path, windows=os.name == "nt")
                is_directory = path in directories
                if not _ordinary(info, is_directory):
                    raise ValueError("release checkout contains a nonregular or aliased path")
                if is_directory:
                    pending.append(path + "/")
                else:
                    found[path] = info
    if set(found) != set(files):
        raise ValueError("release checkout is missing an exact committed path")
    return found


def _verify_blob(root, relative, expected, info):
    mode, oid = expected
    if os.name != "nt" and bool(info.st_mode & stat.S_IXUSR) != (mode == "100755"):
        raise ValueError("release file mode differs from committed blob")
    # Hash exact Git bytes in bounded chunks, without reading or retaining
    # separate Git blob contents, filters, or ignored configuration inputs.
    digest = hashlib.sha1(usedforsecurity=False)
    digest.update(f"blob {info.st_size}\0".encode())
    with _safe_file(root, relative) as source:
        opened = os.fstat(source.fileno())
        if (not _ordinary(opened, False) or not os.path.samestat(info, opened)
                or opened.st_size != info.st_size):
            raise ValueError("release file changed during verification")
        for chunk in iter(lambda: source.read(64 * 1024), b""):
            digest.update(chunk)
        closed = os.fstat(source.fileno())
        if (closed.st_size, closed.st_mtime_ns, closed.st_ctime_ns) != (
                opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns):
            raise ValueError("release file changed during verification")
    if digest.hexdigest() != oid:
        raise ValueError("release worktree bytes differ from committed blob")


def _index(root, files):
    flags = _git(root, "ls-files", "-v", "-z").split(b"\0")
    if any(not row.startswith(b"H ") for row in flags if row):
        raise ValueError("release index has hidden or nonregular entries")
    index = _records(root, ("ls-files", "--stage", "-z"), index=True)
    if index != files or set(row[2:].decode("utf-8") for row in flags if row) != set(files):
        raise ValueError("release index differs from committed tree")


def _snapshot_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def strict_checkout(root, expected, *, required=()):
    """Validate tracked inputs in a fresh private, nonconcurrent checkout.

    This verifies the snapshot, not a transactional lock over future Cargo
    subprocesses. Callers must reserve the clone and recheck before/after build.
    """
    root = Path(root)
    git_dir = root / ".git"
    if (not _SHA.fullmatch(expected) or any(key in os.environ for key in _OVERRIDE)
            or any(key == "GIT_CONFIG" or key.startswith("GIT_CONFIG_") for key in os.environ)
            or not root.is_absolute() or root.resolve(strict=True) != root
            or not _ordinary(root.lstat(), True) or not git_dir.exists()
            or not _ordinary(git_dir.lstat(), True)):
        raise ValueError("release checkout must be an exact independent Git directory")
    # Do not open alternate-store paths or commondir pointers, even when their
    # target happens to be the expected repository. A dedicated clone needs none.
    if os.path.lexists(git_dir / "commondir"):
        raise ValueError("release checkout has a shared Git object or common directory")
    for directory in (git_dir / "objects", git_dir / "objects/info", git_dir / "objects/pack"):
        if not _ordinary(directory.lstat(), True):
            raise ValueError("release Git object directory is not independent")
    if any(os.path.lexists(git_dir / "objects/info" / name) for name in (
            "alternates", "http-alternates")):
        raise ValueError("release checkout has a shared Git object or common directory")
    for name in ("HEAD", "config", "index"):
        if not _ordinary((git_dir / name).lstat(), False):
            raise ValueError("release Git administrative input is not independent")
    if (Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
             .decode().strip()).resolve() != git_dir
            or Path(_git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root
            or Path(_git(root, "rev-parse", "--absolute-git-dir").decode().strip()).resolve() != git_dir
            or _git(root, "rev-parse", "HEAD").decode().strip() != expected):
        raise ValueError("release Git paths or revision differ from independent checkout")
    files = _records(root, ("ls-tree", "-r", "-z", "--full-tree", expected))
    _index(root, files)
    if not set(required) <= set(files):
        raise ValueError("required committed release inputs are missing")
    layout = _layout(root, files)
    for relative, info in layout.items():
        _verify_blob(root, relative, files[relative], info)
    after = _layout(root, files)
    if any(_snapshot_identity(info) != _snapshot_identity(after[relative])
           for relative, info in layout.items()):
        raise ValueError("release files changed during source verification")
    _index(root, files)
    if _git(root, "rev-parse", "HEAD").decode().strip() != expected:
        raise ValueError("release checkout revision changed during verification")


def external_directory(root, target):
    """Admit a real external directory as a parent, not as a build target."""
    root, target = Path(root).resolve(strict=True), Path(target)
    if (not target.is_absolute() or target.resolve(strict=True) != target
            or not _ordinary(target.lstat(), True)
            or target.is_relative_to(root) or root.is_relative_to(target)):
        raise ValueError("release directory must be independent and external")
    return target


def bound_target(root, target, *, setting="CARGO_TARGET_DIR"):
    """Recheck the actual target after build; outputs are now permitted."""
    target = external_directory(root, target)
    if setting not in ("CARGO_TARGET_DIR", "CARGO_BUILD_BUILD_DIR"):
        raise ValueError("unsupported Cargo output directory setting")
    if not os.environ.get(setting) or Path(os.environ[setting]) != target:
        raise ValueError("qualified target differs from actual " + setting)
    return target


def external_target(root, target, *, setting="CARGO_TARGET_DIR"):
    """Require a fresh empty target; dependency caches may remain separate."""
    target = bound_target(root, target, setting=setting)
    with os.scandir(target) as listing:
        if next(listing, None) is not None:
            raise ValueError("release Cargo target must be empty before qualification")
    return target
