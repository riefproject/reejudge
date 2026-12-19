from __future__ import annotations

import io
import re
import stat
import zipfile
import zlib
from pathlib import PurePosixPath

from reejudge.core.constants import (
    DEFAULT_MAX_ZIP_ARCHIVE_BYTES,
    DEFAULT_MAX_ZIP_EXTRACTED_BYTES,
    DEFAULT_MAX_ZIP_FILES,
)
from reejudge.core.errors.exceptions import InvalidZipArchiveError
from reejudge.modules.bundles.dtos.bundle_dto import ValidatedZipEntry

_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_READ_CHUNK_BYTES = 64 * 1024


def _normalize_safe_path(raw_name: str) -> str:
    if not raw_name or "\x00" in raw_name or "\\" in raw_name:
        raise InvalidZipArchiveError(
            "ZIP entry contains an unsafe path.",
            details={"entry": raw_name},
        )
    if raw_name.startswith("/") or _DRIVE_PREFIX_RE.match(raw_name):
        raise InvalidZipArchiveError(
            "ZIP entry must not use an absolute or drive-prefixed path.",
            details={"entry": raw_name},
        )

    parts = PurePosixPath(raw_name).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise InvalidZipArchiveError(
            "ZIP entry contains invalid path traversal segments.",
            details={"entry": raw_name},
        )
    return "/".join(parts)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _inspect_entries(
    zf: zipfile.ZipFile,
    *,
    max_files: int,
    max_extracted_bytes: int,
) -> list[tuple[zipfile.ZipInfo, str]]:
    file_entries: list[tuple[zipfile.ZipInfo, str]] = []
    seen_paths: set[str] = set()
    declared_total = 0

    for info in zf.infolist():
        if _is_symlink(info):
            raise InvalidZipArchiveError(
                "ZIP archive must not contain symbolic links.",
                details={"entry": info.filename},
            )

        if info.is_dir():
            trimmed = info.filename.rstrip("/")
            if trimmed:
                _normalize_safe_path(trimmed)
            continue

        normalized = _normalize_safe_path(info.filename)
        if normalized in seen_paths:
            raise InvalidZipArchiveError(
                "ZIP archive contains duplicate file paths.",
                details={"entry": normalized},
            )
        seen_paths.add(normalized)

        file_entries.append((info, normalized))
        if len(file_entries) > max_files:
            raise InvalidZipArchiveError(
                f"ZIP archive exceeds maximum allowed file count ({max_files}).",
                details={"max_files": max_files},
            )

        declared_total += max(info.file_size, 0)
        if declared_total > max_extracted_bytes:
            raise InvalidZipArchiveError(
                "ZIP archive exceeds maximum allowed uncompressed size.",
                details={"max_extracted_bytes": max_extracted_bytes},
            )

    return file_entries


def validate_zip_archive(
    file_bytes: bytes,
    *,
    max_archive_bytes: int = DEFAULT_MAX_ZIP_ARCHIVE_BYTES,
    max_extracted_bytes: int = DEFAULT_MAX_ZIP_EXTRACTED_BYTES,
    max_files: int = DEFAULT_MAX_ZIP_FILES,
) -> list[ValidatedZipEntry]:
    if not file_bytes:
        raise InvalidZipArchiveError("ZIP archive is empty.")
    if len(file_bytes) > max_archive_bytes:
        raise InvalidZipArchiveError(
            "ZIP archive exceeds maximum allowed compressed size.",
            details={"max_archive_bytes": max_archive_bytes},
        )

    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(file_bytes), "r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError) as exc:
        raise InvalidZipArchiveError("Uploaded file is not a valid ZIP archive.") from exc

    with zf_ctx as zf:
        file_entries = _inspect_entries(
            zf,
            max_files=max_files,
            max_extracted_bytes=max_extracted_bytes,
        )

        # Stream-count actual decompressed bytes to defeat spoofed ZIP headers.
        validated: list[ValidatedZipEntry] = []
        actual_total = 0
        for info, normalized in file_entries:
            entry_bytes = 0
            try:
                with zf.open(info, "r") as stream:
                    while chunk := stream.read(_READ_CHUNK_BYTES):
                        entry_bytes += len(chunk)
                        actual_total += len(chunk)
                        if actual_total > max_extracted_bytes:
                            raise InvalidZipArchiveError(
                                "ZIP archive actual extracted size exceeds limit.",
                                details={"max_extracted_bytes": max_extracted_bytes},
                            )
            except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError) as exc:
                raise InvalidZipArchiveError(
                    "ZIP archive entry could not be safely decompressed.",
                    details={"entry": normalized},
                ) from exc
            validated.append(ValidatedZipEntry(path=normalized, size_bytes=entry_bytes))

    return sorted(validated, key=lambda item: item.path)
