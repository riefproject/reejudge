from __future__ import annotations

import base64
import io
import zipfile

import pytest

from reejudge.core.errors.exceptions import InvalidPayloadError, ResourceNotFoundError
from reejudge.modules.bundles.helpers.bundle_file_helper import (
    classify_bundle_file,
    encode_file_preview,
    list_zip_file_entries,
    normalize_uploaded_bundle_file_path,
    read_zip_archive_files,
    read_zip_file,
)


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_classify_bundle_file_categories() -> None:
    assert classify_bundle_file("manifest.json") == "manifest"
    assert classify_bundle_file("scorer.cpp") == "custom_scorer"
    assert classify_bundle_file("helpers/scorer.py") == "custom_scorer"
    assert classify_bundle_file("communicator.cpp") == "communicator"
    assert classify_bundle_file("grader/cpp/main.cpp") == "grader"
    assert classify_bundle_file("testdata/p_1_1.in") == "test_case_input"
    assert classify_bundle_file("testdata/p_1_1.out") == "test_case_output"
    assert classify_bundle_file("README.md") == "other"


def test_list_read_and_preview_zip_entries() -> None:
    tar_like_binary = b"\x00\x01\xff\xfe"
    zip_bytes = _make_zip(
        {
            "testdata/p_1.in": b"1 2\n",
            "testdata/p_1.out": b"3\n",
            "helpers/scorer.cpp": b"int main() { return 0; }\n",
            "archive.bin": tar_like_binary,
        }
    )

    entries = list_zip_file_entries(zip_bytes)
    assert [path for path, _ in entries] == [
        "archive.bin",
        "helpers/scorer.cpp",
        "testdata/p_1.in",
        "testdata/p_1.out",
    ]

    raw, full_size, is_truncated = read_zip_file(
        zip_bytes,
        "helpers/scorer.cpp",
        max_bytes=8,
    )
    assert raw == b"int main"
    assert is_truncated is True
    assert full_size == len(b"int main() { return 0; }\n")

    encoding, content = encode_file_preview(b"hello\n", is_truncated=False)
    assert encoding == "utf-8"
    assert content == "hello\n"

    binary_encoding, binary_content = encode_file_preview(tar_like_binary, is_truncated=False)
    assert binary_encoding == "base64"
    assert base64.b64decode(binary_content) == tar_like_binary


def test_read_missing_zip_entry_raises_not_found() -> None:
    zip_bytes = _make_zip({"p_1.in": b"1\n"})
    with pytest.raises(ResourceNotFoundError):
        read_zip_file(zip_bytes, "p_1.out")


def test_normalize_uploaded_path_and_read_archive_files() -> None:
    assert normalize_uploaded_bundle_file_path("helpers/scorer.cpp") == "helpers/scorer.cpp"
    with pytest.raises(InvalidPayloadError):
        normalize_uploaded_bundle_file_path("../evil.in")
    with pytest.raises(InvalidPayloadError):
        normalize_uploaded_bundle_file_path("manifest.json")

    zip_bytes = _make_zip({"p_1.in": b"1\n", "manifest.json": b"{}"})
    assert read_zip_archive_files(zip_bytes) == {"p_1.in": b"1\n"}
    assert read_zip_archive_files(zip_bytes, include_manifest=True) == {
        "p_1.in": b"1\n",
        "manifest.json": b"{}",
    }
