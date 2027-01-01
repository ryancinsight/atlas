"""Bounded strict flat ZIP payload for authenticated native evidence.

Read in memory; never extract paths. The future pinned upload action must
qualify against this deliberately narrow archive subset.
"""
from io import BytesIO
import re
import stat
import zlib
from struct import unpack_from
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from atlas_cutoff_artifact import MAX_ARTIFACT_BYTES, require

MAX_FILES = 8
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
NAME = re.compile(r"[a-z][a-z0-9-]{0,63}\.[a-z0-9]{1,8}\Z")


def flat_zip(raw, names):
    require(isinstance(raw, bytes) and 22 <= len(raw) <= MAX_ARTIFACT_BYTES,
            "invalid qualification ZIP size")
    require(type(names) is tuple and 0 < len(names) <= MAX_FILES
            and all(NAME.fullmatch(n) for n in names)
            and len(set(names)) == len(names), "invalid reviewed ZIP file inventory")
    # Exact ordinary EOCD; reject split archives, comments, ZIP64, trailing
    # data and prepended ZIPs rather than trusting zipfile's offset repair.
    end = len(raw) - 22
    magic, disk, central_disk, this_count, count, central_size, central, comment = unpack_from(
        "<4s4H2LH", raw, end)
    require(magic == b"PK\x05\x06" and disk == central_disk == comment == 0
            and this_count == count == len(names) and 0 < central < end
            and central + central_size == end, "invalid qualification ZIP footer")
    # Bound the actual central directory BEFORE zipfile materializes its
    # catalogue. The EOCD's claimed count cannot justify allocation.
    offset = central
    expected_names = {name.encode("ascii") for name in names}
    for _ in range(count):
        require(offset + 46 <= end and raw[offset:offset + 4] == b"PK\x01\x02",
                "invalid qualification ZIP central header")
        name_len, extra_len, comment_len, disk_number = unpack_from("<4H", raw, offset + 28)
        next_offset = offset + 46 + name_len
        require(extra_len == comment_len == disk_number == 0 and next_offset <= end
                and raw[offset + 46:next_offset] in expected_names,
                "invalid qualification ZIP central filename")
        expected_names.remove(raw[offset + 46:next_offset])
        offset = next_offset
    require(not expected_names and offset == end, "qualification ZIP contains hidden central entries")
    with ZipFile(BytesIO(raw)) as archive:
        infos = archive.infolist()
        require(len(infos) == count and {i.orig_filename for i in infos} == set(names)
                and all(i.filename == i.orig_filename for i in infos),
                "inexact or aliased qualification ZIP file inventory")
        require(sum(i.file_size for i in infos) <= MAX_TOTAL_BYTES,
                "qualification ZIP expansion exceeds budget")
        offset = 0
        files = {}
        for info in sorted(infos, key=lambda i: i.header_offset):
            mode = (info.external_attr >> 16) & 0xffff
            require(stat.S_IFMT(mode) in (0, stat.S_IFREG)
                    and not (info.external_attr & 0x10)
                    and not info.extra and not info.comment
                    and info.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                    and 0 < info.file_size <= MAX_FILE_BYTES
                    and info.flag_bits & ~0x808 == 0
                    and info.header_offset == offset and offset + 30 <= central,
                    "unsupported qualification ZIP entry")
            magic, version, flags, method, _, _, crc, compressed, size, n, extra = unpack_from(
                "<4s5H3L2H", raw, offset)
            name_start = offset + 30
            data_start = name_start + n + extra
            data_end = data_start + info.compress_size
            require(magic == b"PK\x03\x04" and version <= 20 and flags == info.flag_bits
                    and method == info.compress_type and extra == 0 and data_end <= central
                    and raw[name_start:name_start + n] == info.filename.encode("ascii"),
                    "invalid qualification ZIP local header")
            compressed_bytes = raw[data_start:data_end]
            if info.compress_type == ZIP_DEFLATED:
                decoder = zlib.decompressobj(-zlib.MAX_WBITS)
                payload = decoder.decompress(compressed_bytes, info.file_size + 1)
                require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
                        "qualification ZIP deflate stream is incomplete or contains hidden data")
            else:
                payload = compressed_bytes
            require(len(payload) == info.file_size and zlib.crc32(payload) == info.CRC,
                    "qualification ZIP expanded size or CRC mismatch")
            files[info.filename] = payload
            expected = (info.CRC, info.compress_size, info.file_size)
            if flags & 8:
                # Canonical signed descriptor only, no ambiguous optional
                # signature or ZIP64 footer. Local fields must be zero.
                require((crc, compressed, size) == (0, 0, 0)
                        and data_end + 16 <= central
                        and unpack_from("<4s3L", raw, data_end) == (b"PK\x07\x08", *expected),
                        "invalid qualification ZIP data descriptor")
                offset = data_end + 16
            else:
                require((crc, compressed, size) == expected,
                        "qualification ZIP header identity mismatch")
                offset = data_end
        require(offset == central, "qualification ZIP contains hidden local entries")
        return files
