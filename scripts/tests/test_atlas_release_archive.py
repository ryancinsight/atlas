"""Test archive bounds, sparse rejection and footer completion."""
import gzip
import io
import json
import sys
import tarfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas_release_archive as tool


A, B = "a" * 40, "b" * 40
NAME, VERSION, REPO = "fixture-crate", "0.2.1", "ryancinsight/fixture"


PACKAGE_PATH = "crates/fixture"


def crate(source, *, changes=None, dirty=False, version=VERSION, path=PACKAGE_PATH):
    files = {
        "Cargo.toml": f'[package]\nname = "{NAME}"\nversion = "{version}"\n'.encode(),
        "Cargo.toml.orig": b"[package]\n",
        "Cargo.lock": f'version = 4\n[[package]]\nname = "{NAME}"\nversion = "{version}"\n'.encode(),
        "build.rs": b"fn main() {}",
        "src/lib.rs": b"pub fn fixture() {}",
        ".cargo_vcs_info.json": json.dumps({"git": {"sha1": source, "dirty": dirty}, "path_in_vcs": path}).encode(),
    }
    files.update(changes or {})
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, content in files.items():
            entry = tarfile.TarInfo(f"{NAME}-{VERSION}/{name}")
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return output.getvalue()


class ArchiveReceipt(unittest.TestCase):
    def test_inflate_budget_includes_headers(self):
        with mock.patch.object(tool, "MAX_EXPANDED", 1024):
            with self.assertRaisesRegex(ValueError, "expanded crate"):
                tool.archive_payload(crate(A), NAME, VERSION, A, PACKAGE_PATH)

    def test_corrupt_footer_and_trailing_expansion(self):
        original = crate(A)
        with self.assertRaises((gzip.BadGzipFile, EOFError)):
            tool.archive_payload(original[:-4], NAME, VERSION, A, PACKAGE_PATH)
        extended = original + gzip.compress(bytes(30_000))
        with mock.patch.object(tool, "MAX_EXPANDED", 20_000):
            with self.assertRaisesRegex(ValueError, "expanded crate"):
                tool.archive_payload(extended, NAME, VERSION, A, PACKAGE_PATH)

    def test_requires_two_zero_end_headers(self):
        raw = gzip.decompress(crate(A))
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            last = archive.getmembers()[-1]
            end = last.offset_data + ((last.size + 511) // 512) * 512
        for zeros in (0, 511, 512, 1023):
            with self.subTest(zeros=zeros), self.assertRaisesRegex(ValueError, "two zero"):
                tool.archive_payload(gzip.compress(raw[:end] + bytes(zeros)),
                                     NAME, VERSION, A, PACKAGE_PATH)
        self.assertTrue(tool.archive_payload(gzip.compress(raw[:end] + bytes(1024)),
                                             NAME, VERSION, A, PACKAGE_PATH))

    def test_sparse_header_rejected(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
            member = tarfile.TarInfo(f"{NAME}-{VERSION}/sparse")
            member.type = tarfile.GNUTYPE_SPARSE
            archive.addfile(member)
        with self.assertRaisesRegex(ValueError, "sparse"):
            tool.archive_payload(data.getvalue(), NAME, VERSION, A, PACKAGE_PATH)

    def test_pax_sparse_map_never_processed(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz", format=tarfile.PAX_FORMAT) as archive:
            member = tarfile.TarInfo(f"{NAME}-{VERSION}/sparse")
            member.pax_headers = {"GNU.sparse.major": "1", "GNU.sparse.minor": "0"}
            archive.addfile(member)
        with self.assertRaisesRegex(ValueError, "sparse"):
            tool.archive_payload(data.getvalue(), NAME, VERSION, A, PACKAGE_PATH)

    def test_solaris_extension_budget(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            member = tarfile.TarInfo(f"{NAME}-{VERSION}/pax")
            member.type, member.size = tarfile.SOLARIS_XHDTYPE, 100
            archive.addfile(member, io.BytesIO(bytes(100)))
        with mock.patch.object(tool, "MAX_METADATA", 32):
            with self.assertRaisesRegex(ValueError, "extension metadata"):
                tool.archive_payload(data.getvalue(), NAME, VERSION, A, PACKAGE_PATH)

    def test_archive_path_escape_and_duplicate_fail(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            member = tarfile.TarInfo(f"{NAME}-{VERSION}/../escape")
            archive.addfile(member, io.BytesIO())
        with self.assertRaisesRegex(ValueError, "invalid or duplicate"):
            tool.archive_payload(data.getvalue(), NAME, VERSION, A, PACKAGE_PATH)


    def test_nonzero_hidden_tail_rejected_even_below_budget(self):
        original = gzip.decompress(crate(A))
        for suffix in (b"hidden tar payload", b"\0" * 4096 + b"hidden"):
            with self.subTest(suffix=suffix[-10:]), self.assertRaisesRegex(ValueError, "trailing"):
                tool.archive_payload(gzip.compress(original + suffix), NAME, VERSION, A, PACKAGE_PATH)

    def test_portable_path_aliases_and_noncanonical_member_rejected(self):
        for changes in ({"src/other": b"x", "SRC/file": b"y"}, {"src/./other": b"x"},
                        {"src//other": b"x"}, {"src/../other": b"x"}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "invalid|colliding"):
                tool.archive_payload(crate(A, changes=changes), NAME, VERSION, A, PACKAGE_PATH)

    def test_normalized_dependency_and_lock_source_graph_rejected(self):
        manifest = f'[package]\nname = "{NAME}"\nversion = "{VERSION}"\n'.encode()
        lock = f'version = 4\n[[package]]\nname = "{NAME}"\nversion = "{VERSION}"\n'.encode()
        cases = (
            {"Cargo.toml": manifest + b'[dependencies]\nforeign = {path = "../foreign"}\n'},
            {"Cargo.toml": manifest + b'[target."cfg(windows)".dependencies]\nforeign = {git = "https://example.invalid"}\n'},
            {"Cargo.lock": lock + b'[[package]]\nname = "sourceless"\nversion = "1.0.0"\n'},
            {"Cargo.lock": lock + b'dependencies = ["absent"]\n'},
            {"Cargo.lock": lock + b'[[package]]\nname = "foreign"\nversion = "1.0.0"\nsource = "git+https://example.invalid"\n'},
        )
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                tool.archive_payload(crate(A, changes=changes), NAME, VERSION, A, PACKAGE_PATH)
