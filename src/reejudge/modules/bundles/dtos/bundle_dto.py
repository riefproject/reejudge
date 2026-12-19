from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, BinaryIO


@dataclass(frozen=True, slots=True)
class ValidatedZipEntry:
    path: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class UploadBundleInputDTO:
    problem_id: int
    uploaded_by_user_id: int
    archive_bytes: bytes
    subtask_points: dict[int, float] | None = None


@dataclass(frozen=True, slots=True)
class CreateBundleRecordDTO:
    problem_id: int
    sha256: str
    storage_path: str
    archive_size_bytes: int
    file_count: int
    manifest_json: dict[str, Any]
    checker_language: str | None
    verification_status: str
    uploaded_by_user_id: int


@dataclass(frozen=True, slots=True)
class BundleDTO:
    id: int
    problem_id: int
    sha256: str
    storage_path: str
    archive_size_bytes: int
    file_count: int
    manifest_json: dict[str, Any]
    checker_language: str | None
    verification_status: str
    verification_log: str | None
    uploaded_by_user_id: int
    created_at: datetime
    is_active: bool = False


@dataclass(frozen=True, slots=True)
class BundleDownloadDTO:
    problem_id: int
    sha256: str
    filename: str
    archive_size_bytes: int
    stream: BinaryIO


@dataclass(frozen=True, slots=True)
class CopyFromProblemInputDTO:
    target_problem_id: int
    source_problem_id: int
    actor_user_id: int


@dataclass(frozen=True, slots=True)
class CopyFromProblemOutputDTO:
    target_problem_id: int
    source_problem_id: int
    config_copied: bool
    copied_bundle: BundleDTO | None
