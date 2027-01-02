from __future__ import annotations

from reejudge.core.errors.exception_handler import (
    build_error_payload,
    reejudge_exception_handler,
)
from reejudge.core.errors.exceptions import (
    BrokerUnavailableError,
    HostCapabilityUnavailableError,
    InvalidHmacSignatureError,
    InvalidLanguageError,
    InvalidPayloadError,
    InvalidZipArchiveError,
    MaxAttemptsExceededError,
    MaxPendingJobsExceededError,
    NoActiveTestcaseBundleError,
    PayloadTooLargeError,
    PermissionDeniedError,
    ReejudgeError,
    ResourceNotFoundError,
)

__all__ = [
    "BrokerUnavailableError",
    "HostCapabilityUnavailableError",
    "InvalidHmacSignatureError",
    "InvalidLanguageError",
    "InvalidPayloadError",
    "InvalidZipArchiveError",
    "MaxAttemptsExceededError",
    "MaxPendingJobsExceededError",
    "NoActiveTestcaseBundleError",
    "PayloadTooLargeError",
    "PermissionDeniedError",
    "ReejudgeError",
    "ResourceNotFoundError",
    "build_error_payload",
    "reejudge_exception_handler",
]
