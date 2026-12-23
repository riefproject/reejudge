from __future__ import annotations

from drf_spectacular.utils import OpenApiExample

BUNDLE_UPLOAD_READY_EXAMPLE = OpenApiExample(
    name="BundleUploadReadyResponse",
    value={
        "id": 12,
        "problem_id": 107,
        "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "archive_size_bytes": 4096,
        "file_count": 7,
        "checker_language": None,
        "verification_status": "READY",
        "is_active": True,
        "manifest_json": {
            "schema_version": 1,
            "mode": "BATCH_WITH_SUBTASKS",
            "subtasks": [{"id": 1, "points": 30.0}, {"id": 2, "points": 70.0}],
            "test_groups": [
                {
                    "id": 1,
                    "test_cases": [
                        {
                            "case_index": 1,
                            "input": "prob_1_1.in",
                            "output": "prob_1_1.out",
                            "subtask_ids": [1],
                        }
                    ],
                }
            ],
            "custom_scorer": None,
        },
        "created_at": "2026-12-19T10:00:00Z",
    },
    response_only=True,
    status_codes=["201"],
)

BUNDLE_UPLOAD_VERIFYING_EXAMPLE = OpenApiExample(
    name="BundleUploadVerifyingResponse",
    value={
        "id": 13,
        "problem_id": 107,
        "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        "archive_size_bytes": 6144,
        "file_count": 8,
        "checker_language": "CPP20",
        "verification_status": "VERIFYING",
        "is_active": False,
        "manifest_json": {
            "schema_version": 1,
            "mode": "BATCH",
            "subtasks": [],
            "test_groups": [
                {
                    "id": -1,
                    "test_cases": [
                        {
                            "case_index": 1,
                            "input": "prob_1.in",
                            "output": "prob_1.out",
                            "subtask_ids": [-1],
                        }
                    ],
                }
            ],
            "custom_scorer": {"path": "helpers/scorer.cpp", "language": "CPP20"},
        },
        "created_at": "2026-12-19T10:05:00Z",
    },
    response_only=True,
    status_codes=["202"],
)

ERROR_INVALID_ZIP_EXAMPLE = OpenApiExample(
    name="InvalidZipArchiveError",
    value={
        "error": {
            "code": "INVALID_ZIP_ARCHIVE",
            "message": "ZIP entry contains invalid path traversal segments.",
            "details": {"entry": "../evil.txt"},
        }
    },
    response_only=True,
    status_codes=["400"],
)

ERROR_INVALID_HMAC_EXAMPLE = OpenApiExample(
    name="InvalidHmacSignatureError",
    value={
        "error": {
            "code": "INVALID_HMAC_SIGNATURE",
            "message": "Invalid worker HMAC signature.",
            "details": {},
        }
    },
    response_only=True,
    status_codes=["401"],
)

COPY_FROM_REQUEST_EXAMPLE = OpenApiExample(
    name="CopyFromProblemRequest",
    value={"source_problem_id": 101},
    request_only=True,
)

COPY_FROM_RESPONSE_EXAMPLE = OpenApiExample(
    name="CopyFromProblemResponse",
    value={
        "target_problem_id": 107,
        "source_problem_id": 101,
        "config_copied": True,
        "copied_bundle": BUNDLE_UPLOAD_READY_EXAMPLE.value,
    },
    response_only=True,
    status_codes=["200"],
)

BUNDLE_FILES_RESPONSE_EXAMPLE = OpenApiExample(
    name="BundleFilesResponse",
    value={
        "bundle_id": 12,
        "problem_id": 107,
        "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "verification_status": "READY",
        "is_active": True,
        "files": [
            {"path": "p_1.in", "size_bytes": 6, "category": "test_case_input"},
            {"path": "p_1.out", "size_bytes": 5, "category": "test_case_output"},
            {"path": "helpers/scorer.cpp", "size_bytes": 64, "category": "custom_scorer"},
            {"path": "manifest.json", "size_bytes": 512, "category": "manifest"},
        ],
    },
    response_only=True,
    status_codes=["200"],
)

BUNDLE_FILE_CONTENT_RESPONSE_EXAMPLE = OpenApiExample(
    name="BundleFileContentResponse",
    value={
        "path": "helpers/scorer.cpp",
        "size_bytes": 64,
        "preview_size_bytes": 64,
        "is_truncated": False,
        "encoding": "utf-8",
        "content": "int main() { return 0; }\n",
    },
    response_only=True,
    status_codes=["200"],
)
