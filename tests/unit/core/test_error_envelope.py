from __future__ import annotations

import pytest
from rest_framework import exceptions as drf_exceptions

from reejudge.core.errors import (
    InvalidHmacSignatureError,
    InvalidLanguageError,
    InvalidZipArchiveError,
    MaxAttemptsExceededError,
    MaxPendingJobsExceededError,
    NoActiveTestcaseBundleError,
    PayloadTooLargeError,
    PermissionDeniedError,
    ReejudgeError,
    ResourceNotFoundError,
    reejudge_exception_handler,
)


@pytest.mark.parametrize(
    ("exc", "expected_status", "expected_code"),
    [
        (InvalidLanguageError(), 400, "INVALID_LANGUAGE"),
        (PayloadTooLargeError(), 400, "PAYLOAD_TOO_LARGE"),
        (InvalidZipArchiveError("bad zip"), 400, "INVALID_ZIP_ARCHIVE"),
        (InvalidHmacSignatureError(), 401, "INVALID_HMAC_SIGNATURE"),
        (PermissionDeniedError(), 403, "PERMISSION_DENIED"),
        (MaxAttemptsExceededError(), 403, "MAX_ATTEMPTS_EXCEEDED"),
        (ResourceNotFoundError(), 404, "RESOURCE_NOT_FOUND"),
        (NoActiveTestcaseBundleError(details={"problem_id": 7}), 409, "NO_ACTIVE_TESTCASE_BUNDLE"),
        (MaxPendingJobsExceededError(), 429, "MAX_PENDING_JOBS_EXCEEDED"),
    ],
)
def test_reejudge_errors_format_canonical_envelope(
    exc: ReejudgeError,
    expected_status: int,
    expected_code: str,
) -> None:
    response = reejudge_exception_handler(exc, {})
    assert response is not None
    assert response.status_code == expected_status
    assert response.data == {
        "error": {
            "code": expected_code,
            "message": exc.message,
            "details": exc.details,
        }
    }


def test_drf_validation_error_wrapped_in_canonical_envelope() -> None:
    exc = drf_exceptions.ValidationError({"language": ["Unsupported language."]})
    response = reejudge_exception_handler(exc, {})
    assert response is not None
    assert response.status_code == 400
    assert response.data["error"]["code"] == "INVALID_PAYLOAD"
    assert "language" in response.data["error"]["details"]


def test_drf_auth_error_wrapped_in_canonical_envelope() -> None:
    exc = drf_exceptions.NotAuthenticated()
    response = reejudge_exception_handler(exc, {})
    assert response is not None
    assert response.status_code == 401
    assert response.data["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_unhandled_exception_returns_none() -> None:
    assert reejudge_exception_handler(RuntimeError("boom"), {}) is None
