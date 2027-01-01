"""Bounded, source-identified Cargo archive payload reader for release receipts."""
from __future__ import annotations

import gzip
import hashlib
import io
import tarfile
import tomllib
from dataclasses import dataclass
import re
from atlas_release_provider import identity, strict

MAX_ARCHIVE = 100 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_MEMBERS = 100_000
MAX_METADATA = 1024 * 1024
CHUNK_BYTES = 128 * 1024


class BoundedInflate:
    """Bound the entire decompressed tar, including headers and PAX records."""
    def __init__(self, stream, limit):
        self.stream, self.remaining = stream, limit

    def read(self, size=-1):
        limit = self.remaining + 1
        block = self.stream.read(limit if size < 0 else min(size, limit))
        if len(block) > self.remaining:
            raise ValueError("expanded crate exceeds receipt budget")
        self.remaining -= len(block)
        return block

class BoundedTarInfo(tarfile.TarInfo):
    @classmethod
    def fromtarfile(cls, archive):
        try:
            return super().fromtarfile(archive)
        except tarfile.EOFHeaderError:
            # tarfile normally treats one zero block (or physical EOF) as
            # termination. Require the second full zero header explicitly.
            if archive.fileobj.read(tarfile.BLOCKSIZE) != bytes(tarfile.BLOCKSIZE):
                raise ValueError("crate tar lacks two zero end-of-archive blocks")
            archive.receipt_eof = True
            raise

    @classmethod
    def checked(cls, entry):
        if entry.type == tarfile.GNUTYPE_SPARSE:
            raise ValueError("sparse crate member")
        if entry.type in (tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.SOLARIS_XHDTYPE,
                          tarfile.GNUTYPE_LONGNAME,
                          tarfile.GNUTYPE_LONGLINK) and entry.size > MAX_METADATA:
            raise ValueError("oversized tar extension metadata")
        return entry

    @classmethod
    def frombuf(cls, buf, encoding, errors):
        return cls.checked(super().frombuf(buf, encoding, errors))

    @classmethod
    def _frombuf(cls, buf, encoding, errors, **kwargs):
        # Python 3.14 dispatches through the internal parser directly.
        return cls.checked(super()._frombuf(buf, encoding, errors, **kwargs))

    # Block every PAX sparse decoder before it creates maps or synthesizes holes.
    def _reject_sparse(self, *args):
        raise ValueError("sparse crate member")

    _proc_sparse = _proc_gnusparse_00 = _proc_gnusparse_01 = _proc_gnusparse_10 = _reject_sparse

@dataclass(frozen=True)
class FileIdentity:
    sha256: str
    git_blob: str


def _standalone_metadata(manifest, lock, name, version):
    package = manifest["package"]
    if any(key in manifest for key in ("workspace", "patch", "replace")) or "workspace" in package:
        raise ValueError("normalized crate retains a workspace or alternate source")
    for table in (manifest, *manifest.get("target", {}).values()):
        for kind in ("dependencies", "dev-dependencies", "build-dependencies"):
            for dependency in table.get(kind, {}).values():
                if isinstance(dependency, dict) and any(
                        key in dependency for key in ("path", "git", "registry", "registry-index", "workspace")):
                    raise ValueError("normalized crate retains a non-registry dependency")
    records = lock.get("package")
    if lock.get("version") != 4 or not isinstance(records, list):
        raise ValueError("standalone crate lock lacks exact package inventory")
    seen, root_count = set(), 0
    for record in records:
        key = (record["name"], record["version"], record.get("source"))
        if (not isinstance(key[0], str) or not identity.NAME.fullmatch(key[0])
                or not isinstance(key[1], str) or not identity.VERSION.fullmatch(key[1])
                or key[2] is not None and not isinstance(key[2], str)):
            raise ValueError("invalid standalone lock package identity")
        if key in seen:
            raise ValueError("duplicate standalone lock identity")
        seen.add(key)
        if key == (name, version, None):
            root_count += 1
            if "checksum" in record:
                raise ValueError("invalid standalone root checksum")
        elif (key[2] != "registry+https://github.com/rust-lang/crates.io-index"
              or not re.fullmatch(r"[0-9a-f]{64}", record.get("checksum", ""))):
            raise ValueError("standalone lock contains a non-registry or unverified identity")
    if root_count != 1:
        raise ValueError("standalone lock lacks exact crate identity")
    for record in records:
        dependencies = record.get("dependencies", [])
        if not isinstance(dependencies, list) or any(not isinstance(item, str) for item in dependencies):
            raise ValueError("malformed standalone dependency edges")
        for dependency in dependencies:
            parts = dependency.split(" ", 2)
            candidates = [key for key in seen if key[0] == parts[0]
                          and (len(parts) < 2 or key[1] == parts[1])
                          and (len(parts) < 3 or parts[2] == f"({key[2]})")]
            if len(candidates) != 1:
                raise ValueError("missing or ambiguous standalone dependency edge")


_strict_json = identity.parse_json


def archive_payload(data: bytes, name: str, version: str, expected_source: str,
                    package_path: str) -> dict[str, FileIdentity]:
    """Compare every packaged file, omitting only Cargo's commit receipt itself."""
    if len(data) > MAX_ARCHIVE:
        raise ValueError("crate archive exceeds receipt budget")
    prefix = f"{name}-{version}"
    seen, payload, metadata = set(), {}, {}
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as inflated:
        bounded = BoundedInflate(inflated, MAX_EXPANDED)
        with tarfile.open(fileobj=bounded, mode="r|", tarinfo=BoundedTarInfo) as archive:
            for entry in archive:
                parts = entry.name.split("/")
                if (len(seen) >= MAX_MEMBERS or len(parts) < 2 or parts[0] != prefix
                        or any(part in ("", ".", "..") for part in parts)
                        or entry.name in seen):
                    raise ValueError("invalid or duplicate crate member")
                seen.add(entry.name)
                if entry.issparse() or entry.type not in (tarfile.REGTYPE, tarfile.AREGTYPE):
                    raise ValueError("crate receipt requires non-sparse regular members")
                if type(entry.size) is not int or entry.size < 0 or entry.size > MAX_EXPANDED:
                    raise ValueError("expanded crate exceeds receipt budget")
                key = "/".join(parts[1:])
                digest = hashlib.sha256()
                git_blob = hashlib.sha1(usedforsecurity=False)
                git_blob.update(f"blob {entry.size}\0".encode())
                count = 0
                with archive.extractfile(entry) as stream:
                    if key in {"Cargo.toml", "Cargo.lock", ".cargo_vcs_info.json"}:
                        if entry.size > MAX_METADATA:
                            raise ValueError("oversized crate identity metadata")
                        content = stream.read()
                        metadata[key] = content
                        count = len(content)
                        digest.update(content)
                        git_blob.update(content)
                    else:
                        while block := stream.read(CHUNK_BYTES):
                            count += len(block)
                            digest.update(block)
                            git_blob.update(block)
                if count != entry.size:
                    raise ValueError("truncated crate member")
                if key != ".cargo_vcs_info.json":
                    payload[key] = FileIdentity(digest.hexdigest(), git_blob.hexdigest())
            if not getattr(archive, "receipt_eof", False):
                raise ValueError("crate tar lacks two zero end-of-archive blocks")
            # Read buffered data through the tar stream, not only the underlying
            # inflater. Reject a second tar payload or nonzero trailing bytes.
            while block := archive.fileobj.read(CHUNK_BYTES):
                if any(block):
                    raise ValueError("nonzero trailing crate tar data")
        # Ensure the gzip footer and any remaining inflated bytes are consumed.
        while block := bounded.read(CHUNK_BYTES):
            if any(block):
                raise ValueError("nonzero trailing crate tar data")
    strict.validate_portable_paths([*payload, ".cargo_vcs_info.json"])
    if not {"Cargo.toml", "Cargo.toml.orig", "Cargo.lock"} <= payload.keys():
        raise ValueError("crate manifest or lock inventory is incomplete")
    try:
        manifest = tomllib.loads(metadata["Cargo.toml"].decode())
        package = manifest["package"]
        lock = tomllib.loads(metadata["Cargo.lock"].decode())
        vcs = _strict_json(metadata[".cargo_vcs_info.json"])
        source = vcs["git"]
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise ValueError("invalid or missing crate identity metadata") from error
    if (not isinstance(package, dict) or not isinstance(source, dict)
            or set(vcs) != {"git", "path_in_vcs"} or not set(source) <= {"sha1", "dirty"}
            or package.get("name") != name or package.get("version") != version
            or source.get("sha1") != expected_source
            or source.get("dirty", False) is not False
            or vcs.get("path_in_vcs") != package_path):
        raise ValueError("crate identity or clean source mismatch")
    _standalone_metadata(manifest, lock, name, version)
    return payload
