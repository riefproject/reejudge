from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, BinaryIO


@dataclass(frozen=True, slots=True)
class ValidatedZipEntry:
    path: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class BundleGradingTargetDTO:
    bank_problem_id: int
    active_bundle_id: int | None
    grading_type: str
    scoring_style: str
    checker_type: str
    float_epsilon: float | None
    time_limit_ms: int
    memory_limit_kb: int
    max_score: float = 100.0
    problem_id: int = 0
    storage_scope_id: int = 0


@dataclass(frozen=True, slots=True)
class UploadBundleInputDTO:
    problem_id: int
    uploaded_by_user_id: int
    archive_bytes: bytes
    subtask_points: dict[int, float] | None = None
    merge_scope: str | None = None


@dataclass(frozen=True, slots=True)
class UploadBankBundleInputDTO:
    bank_problem_id: int
    uploaded_by_user_id: int
    archive_bytes: bytes
    subtask_points: dict[int, float] | None = None
    merge_scope: str | None = None


@dataclass(frozen=True, slots=True)
class UploadBundleFileInputDTO:
    problem_id: int
    bundle_id: int | None
    uploaded_by_user_id: int
    path: str
    file_bytes: bytes


@dataclass(frozen=True, slots=True)
class UploadBankBundleFileInputDTO:
    bank_problem_id: int
    bundle_id: int | None
    uploaded_by_user_id: int
    path: str
    file_bytes: bytes


@dataclass(frozen=True, slots=True)
class DeleteBundleFileInputDTO:
    problem_id: int
    bundle_id: int
    uploaded_by_user_id: int
    path: str | None = None
    scope: str | None = None


@dataclass(frozen=True, slots=True)
class DeleteBankBundleFileInputDTO:
    bank_problem_id: int
    bundle_id: int
    uploaded_by_user_id: int
    path: str | None = None
    scope: str | None = None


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
    bank_problem_id: int = 0
    verification_log: str | None = None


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
    bank_problem_id: int = 0
    is_active: bool = False


@dataclass(frozen=True, slots=True)
class BundleFileEntryDTO:
    path: str
    size_bytes: int
    category: str


@dataclass(frozen=True, slots=True)
class BundleFileListDTO:
    bundle_id: int
    problem_id: int
    sha256: str
    verification_status: str
    is_active: bool
    files: list[BundleFileEntryDTO]


@dataclass(frozen=True, slots=True)
class BundleFileContentDTO:
    path: str
    size_bytes: int
    preview_size_bytes: int
    is_truncated: bool
    encoding: str
    content: str


@dataclass(frozen=True, slots=True)
class BundleFileDownloadDTO:
    path: str
    filename: str
    content: bytes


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
