from __future__ import annotations

import base64
import io
import re
import zipfile
from pathlib import PurePosixPath

from reejudge.core.errors.exceptions import (
    InvalidPayloadError,
    PayloadTooLargeError,
    ResourceNotFoundError,
)
from reejudge.modules.bundles.helpers.judgels_manifest_helper import MANIFEST_FILENAME

MAX_BUNDLE_FILE_PREVIEW_BYTES = 256 * 1024
BUNDLE_SCOPE_TEST_DATA = "test_data"
BUNDLE_SCOPE_HELPERS = "helpers"
BUNDLE_SCOPE_ALL = "all"
_TEST_DATA_CATEGORIES = frozenset({"test_case_input", "test_case_output"})
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")

_FILE_CATEGORY_BY_NAME: dict[str, str] = {
    MANIFEST_FILENAME: "manifest",
    "scorer.cpp": "custom_scorer",
    "helpers/scorer.cpp": "custom_scorer",
    "scorer.py": "custom_scorer",
    "helpers/scorer.py": "custom_scorer",
    "communicator.cpp": "communicator",
    "helpers/communicator.cpp": "communicator",
    "communicator.py": "communicator",
    "helpers/communicator.py": "communicator",
}


def normalize_bundle_entry_path(path: str) -> str:
    return path.replace("\\", "/").lstrip("/")


def normalize_uploaded_bundle_file_path(path: str) -> str:
    raw = path.strip()
    if not raw or "\x00" in raw or "\\" in raw:
        raise InvalidPayloadError(
            "Bundle file path is invalid.",
            details={"path": path},
        )
    if raw.startswith("/") or _DRIVE_PREFIX_RE.match(raw):
        raise InvalidPayloadError(
            "Bundle file path must be relative to the problem collection.",
            details={"path": path},
        )
    parts = PurePosixPath(raw).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise InvalidPayloadError(
            "Bundle file path contains invalid segments.",
            details={"path": path},
        )
    normalized = "/".join(parts)
    if normalized == MANIFEST_FILENAME:
        raise InvalidPayloadError(
            "manifest.json is generated automatically and cannot be edited directly.",
            details={"path": path},
        )
    return normalized


def classify_bundle_file(path: str) -> str:
    normalized = normalize_bundle_entry_path(path)
    if normalized in _FILE_CATEGORY_BY_NAME:
        return _FILE_CATEGORY_BY_NAME[normalized]
    if normalized.startswith("grader/"):
        return "grader"
    lower = normalized.lower()
    if lower.endswith(".in"):
        return "test_case_input"
    if lower.endswith(".out"):
        return "test_case_output"
    return "other"


def read_zip_archive_files(
    zip_bytes: bytes,
    *,
    include_manifest: bool = False,
) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            path = normalize_bundle_entry_path(info.filename)
            if not path or (not include_manifest and path == MANIFEST_FILENAME):
                continue
            with archive.open(info, "r") as stream:
                files[path] = stream.read()
    return files


def list_zip_file_entries(zip_bytes: bytes) -> list[tuple[str, int]]:
    entries: dict[str, int] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            path = normalize_bundle_entry_path(info.filename)
            if path:
                entries[path] = max(entries.get(path, 0), info.file_size)
    return sorted(entries.items(), key=lambda item: item[0])


def read_zip_file(
    zip_bytes: bytes,
    path: str,
    *,
    max_bytes: int | None = None,
) -> tuple[bytes, int, bool]:
    normalized = normalize_bundle_entry_path(path)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as archive:
        info = next(
            (
                member
                for member in archive.infolist()
                if not member.is_dir()
                and normalize_bundle_entry_path(member.filename) == normalized
            ),
            None,
        )
        if info is None:
            raise ResourceNotFoundError(
                "Bundle file not found.",
                details={"path": path},
            )
        with archive.open(info, "r") as stream:
            if max_bytes is None:
                raw = stream.read()
                return raw, len(raw), False
            raw = stream.read(max_bytes + 1)
    is_truncated = len(raw) > max_bytes
    return raw[:max_bytes], info.file_size, is_truncated


def encode_file_preview(raw_bytes: bytes, *, is_truncated: bool) -> tuple[str, str]:
    if b"\x00" in raw_bytes:
        return "base64", base64.b64encode(raw_bytes).decode("ascii")
    if is_truncated:
        return "utf-8", raw_bytes.decode("utf-8", errors="replace")
    try:
        return "utf-8", raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return "base64", base64.b64encode(raw_bytes).decode("ascii")


def validate_file_collection_update(
    files: dict[str, bytes],
    normalized_path: str,
    file_bytes: bytes,
    *,
    max_files: int,
    max_extracted_bytes: int,
) -> None:
    path_prefix = normalized_path + "/"
    if any(
        existing.startswith(path_prefix) or normalized_path.startswith(existing + "/")
        for existing in files
    ):
        raise InvalidPayloadError(
            "Bundle file path conflicts with an existing file or directory.",
            details={"path": normalized_path},
        )
    projected_count = len(files) + (0 if normalized_path in files else 1) + 1
    if projected_count > max_files:
        raise PayloadTooLargeError(
            "Problem file collection exceeds the maximum file count.",
            details={"max_files": max_files},
        )
    projected_bytes = sum(
        len(data) for path, data in files.items() if path != normalized_path
    ) + len(file_bytes)
    if projected_bytes > max_extracted_bytes:
        raise PayloadTooLargeError(
            "Problem file collection exceeds the maximum extracted size.",
            details={"max_bytes": max_extracted_bytes},
        )


def is_file_in_scope(path: str, scope: str) -> bool:
    category = classify_bundle_file(path)
    if category == "manifest":
        return False
    if scope == BUNDLE_SCOPE_ALL:
        return True
    if scope == BUNDLE_SCOPE_TEST_DATA:
        return category in _TEST_DATA_CATEGORIES
    if scope == BUNDLE_SCOPE_HELPERS:
        return category not in _TEST_DATA_CATEGORIES
    raise InvalidPayloadError(
        "Unsupported bundle file scope.",
        details={"scope": scope},
    )


def merge_scoped_files(
    existing_files: dict[str, bytes],
    uploaded_files: dict[str, bytes],
    merge_scope: str,
    *,
    max_files: int,
    max_extracted_bytes: int,
) -> dict[str, bytes]:
    if merge_scope not in (BUNDLE_SCOPE_TEST_DATA, BUNDLE_SCOPE_HELPERS):
        raise InvalidPayloadError(
            "merge_scope must be 'test_data' or 'helpers'.",
            details={"merge_scope": merge_scope},
        )
    merged = dict(existing_files)
    for raw_path, content in uploaded_files.items():
        normalized = normalize_uploaded_bundle_file_path(raw_path)
        validate_file_collection_update(
            merged,
            normalized,
            content,
            max_files=max_files,
            max_extracted_bytes=max_extracted_bytes,
        )
        merged[normalized] = content
    return merged
