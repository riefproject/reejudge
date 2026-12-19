from __future__ import annotations

import io
import struct
import zipfile

import pytest

from reejudge.core.errors.exceptions import InvalidZipArchiveError
from reejudge.modules.bundles.helpers import validate_zip_archive


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_validate_zip_archive_accepts_valid_archive() -> None:
    archive = _make_zip(
        {
            "testdata/prob_1.in": b"1 2\n",
            "testdata/prob_1.out": b"3\n",
        }
    )
    entries = validate_zip_archive(archive)
    assert [(e.path, e.size_bytes) for e in entries] == [
        ("testdata/prob_1.in", 4),
        ("testdata/prob_1.out", 2),
    ]


def test_validate_zip_archive_rejects_empty_and_corrupted_bytes() -> None:
    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(b"")

    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(b"not a zip archive at all")


def test_validate_zip_archive_rejects_oversized_archive() -> None:
    archive = _make_zip({"prob_1.in": b"abc"})
    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(archive, max_archive_bytes=len(archive) - 1)


def test_validate_zip_archive_rejects_too_many_files() -> None:
    archive = _make_zip({f"prob_{i}.in": b"1" for i in range(1, 6)})
    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(archive, max_files=4)


def test_validate_zip_archive_rejects_declared_zip_bomb() -> None:
    archive = _make_zip({"bomb.txt": b"0" * (200 * 1024)})
    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(archive, max_extracted_bytes=100 * 1024)


def test_validate_zip_archive_rejects_spoofed_header_bomb() -> None:
    # Build a real compressed ZIP (256 KB zeros), then lie about uncompressed size in headers.
    raw = bytearray(_make_zip({"spoof.txt": b"\x00" * (256 * 1024)}))

    lfh_pos = raw.index(b"PK\x03\x04")
    struct.pack_into("<I", raw, lfh_pos + 22, 16)

    cdh_pos = raw.index(b"PK\x01\x02")
    struct.pack_into("<I", raw, cdh_pos + 24, 16)

    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(bytes(raw), max_extracted_bytes=32 * 1024)


@pytest.mark.parametrize(
    "evil_path",
    [
        "../evil.txt",
        "testdata/../../etc/passwd",
        "/etc/passwd",
        "C:evil.txt",
        "testdata\\evil.txt",
    ],
)
def test_validate_zip_archive_rejects_zip_slip_paths(evil_path: str) -> None:
    archive = _make_zip({evil_path: b"owned"})
    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(archive)


def test_validate_zip_archive_rejects_symlink_entry() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("link_to_secret")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")

    with pytest.raises(InvalidZipArchiveError):
        validate_zip_archive(buf.getvalue())
