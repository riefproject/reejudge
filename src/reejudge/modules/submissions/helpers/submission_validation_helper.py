from __future__ import annotations

import hashlib
from collections.abc import Sequence

from reejudge.core.constants import (
    DEFAULT_MAX_CUSTOM_INPUT_BYTES,
    DEFAULT_MAX_SOURCE_BYTES,
)
from reejudge.core.enums import JobPriority, LanguageCode, ProblemMode
from reejudge.core.errors.exceptions import (
    ContestEndedError,
    ContestNotStartedError,
    InvalidLanguageError,
    InvalidPayloadError,
    PayloadTooLargeError,
)
from reejudge.core.interfaces.contest_context_interface import ExamWindowBlockDTO

_SUPPORTED_LANGUAGES = frozenset(lang.value for lang in LanguageCode)
_HIGH_PRIORITY_MODES = frozenset({ProblemMode.EXAM.value, ProblemMode.CONTEST.value})


def validate_source_code(
    source_code: str,
    *,
    max_bytes: int = DEFAULT_MAX_SOURCE_BYTES,
) -> int:
    if not source_code or not source_code.strip():
        raise InvalidPayloadError(
            "Source code must not be empty.",
            details={"field": "source_code"},
        )
    size_bytes = len(source_code.encode("utf-8"))
    if size_bytes > max_bytes:
        raise PayloadTooLargeError(
            f"Source code exceeds maximum allowed size ({max_bytes} bytes).",
            details={"field": "source_code", "max_bytes": max_bytes, "size_bytes": size_bytes},
        )
    return size_bytes


def validate_custom_input(
    custom_input: str,
    *,
    max_bytes: int = DEFAULT_MAX_CUSTOM_INPUT_BYTES,
) -> int:
    size_bytes = len(custom_input.encode("utf-8"))
    if size_bytes > max_bytes:
        raise PayloadTooLargeError(
            f"Custom input exceeds maximum allowed size ({max_bytes} bytes).",
            details={"field": "custom_input", "max_bytes": max_bytes, "size_bytes": size_bytes},
        )
    return size_bytes


def validate_allowed_language(
    language: str,
    allowed_languages: Sequence[str],
) -> str:
    if language not in _SUPPORTED_LANGUAGES or language not in allowed_languages:
        raise InvalidLanguageError(
            f"Language '{language}' is not allowed for this problem.",
            details={"language": language, "allowed_languages": list(allowed_languages)},
        )
    return language


def determine_submit_priority(
    *,
    problem_mode: str,
    is_rejudge: bool = False,
    is_custom_run: bool = False,
) -> JobPriority:
    if is_rejudge or is_custom_run:
        return JobPriority.LOW
    if problem_mode in _HIGH_PRIORITY_MODES:
        return JobPriority.HIGH
    return JobPriority.NORMAL


def compute_source_sha256(source_code: str) -> str:
    return hashlib.sha256(source_code.encode("utf-8")).hexdigest()


def raise_if_exam_window_blocked(
    block: ExamWindowBlockDTO | None,
    *,
    allow_after_end: bool = False,
) -> None:
    if block is None:
        return
    details: dict[str, object] = {
        "contest_id": block.contest_id,
        "contest_title": block.contest_title,
        "start_time": block.start_time.isoformat(),
        "end_time": block.end_time.isoformat(),
    }
    if block.reason == "NOT_STARTED":
        raise ContestNotStartedError(
            "This exam contest has not started yet.",
            details=details,
        )
    if block.reason == "ENDED" and not allow_after_end:
        raise ContestEndedError(
            "This exam contest has already ended.",
            details=details,
        )
