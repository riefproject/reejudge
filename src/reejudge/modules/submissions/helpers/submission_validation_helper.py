from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import datetime

from reejudge.core.constants import (
    DEFAULT_MAX_CUSTOM_INPUT_BYTES,
    DEFAULT_MAX_SOURCE_BYTES,
)
from reejudge.core.enums import JobPriority, LanguageCode, ProblemMode
from reejudge.core.errors.exceptions import (
    ContestEndedError,
    ContestNotStartedError,
    ExamBankLockedError,
    ExamSessionLockedError,
    ExamSubmissionLockedError,
    InvalidLanguageError,
    InvalidPayloadError,
    PayloadTooLargeError,
)
from reejudge.core.helpers.time_helper import to_utc
from reejudge.core.interfaces.contest_context_interface import (
    ActiveExamBankLockDTO,
    ActiveExamSessionDTO,
    ExamWindowBlockDTO,
)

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


def _session_lock_details(session: ActiveExamSessionDTO) -> dict[str, object]:
    return {
        "contest_id": session.contest_id,
        "contest_title": session.contest_title,
        "course_id": session.course_id,
        "allowed_problem_ids": sorted(session.allowed_problem_ids),
        "started_at": session.started_at.isoformat(),
        "ends_at": session.ends_at.isoformat(),
    }


def raise_if_exam_session_conflicts(
    session: ActiveExamSessionDTO | None,
    *,
    problem_id: int,
) -> None:
    if session is None or problem_id in session.allowed_problem_ids:
        return
    raise ExamSessionLockedError(
        "You have an active exam session; other problems and previous submissions "
        "are temporarily locked until your exam ends.",
        details=_session_lock_details(session),
    )


def raise_if_exam_bank_locked(
    *,
    problem_id: int,
    bank_problem_id: int | None,
    locks: Sequence[ActiveExamBankLockDTO],
) -> None:
    if bank_problem_id is None or not locks:
        return
    # Active exam problems must not be cross-locked by another overlapping active exam
    # that happens to share the same canonical bank problem.
    if any(problem_id in lock.exam_problem_ids for lock in locks):
        return
    for lock in locks:
        if bank_problem_id in lock.exam_bank_problem_ids:
            raise ExamBankLockedError(
                "This problem shares a bank problem with an active exam and is temporarily locked.",
                details={
                    "contest_id": lock.contest_id,
                    "contest_title": lock.contest_title,
                    "start_time": lock.start_time.isoformat(),
                    "end_time": lock.end_time.isoformat(),
                },
            )


def check_submission_exam_lock(
    *,
    problem_id: int,
    bank_problem_id: int | None,
    submitted_at: datetime,
    locks: Sequence[ActiveExamBankLockDTO],
    session: ActiveExamSessionDTO | None = None,
) -> tuple[str, dict[str, object]] | None:
    sub_utc = to_utc(submitted_at)
    if session is not None and (
        problem_id not in session.allowed_problem_ids or sub_utc < to_utc(session.started_at)
    ):
        return ("SESSION", _session_lock_details(session))

    if bank_problem_id is not None and locks:
        matching_locks = [lock for lock in locks if problem_id in lock.exam_problem_ids]
        if matching_locks:
            for lock in matching_locks:
                if sub_utc < to_utc(lock.start_time):
                    return (
                        "BANK",
                        {
                            "contest_id": lock.contest_id,
                            "contest_title": lock.contest_title,
                            "start_time": lock.start_time.isoformat(),
                            "end_time": lock.end_time.isoformat(),
                        },
                    )
            return None

        for lock in locks:
            if bank_problem_id in lock.exam_bank_problem_ids:
                return (
                    "BANK",
                    {
                        "contest_id": lock.contest_id,
                        "contest_title": lock.contest_title,
                        "start_time": lock.start_time.isoformat(),
                        "end_time": lock.end_time.isoformat(),
                    },
                )
    return None


def raise_if_submission_exam_locked(
    *,
    problem_id: int,
    bank_problem_id: int | None,
    submitted_at: datetime,
    locks: Sequence[ActiveExamBankLockDTO],
    session: ActiveExamSessionDTO | None = None,
) -> None:
    lock_hit = check_submission_exam_lock(
        problem_id=problem_id,
        bank_problem_id=bank_problem_id,
        submitted_at=submitted_at,
        locks=locks,
        session=session,
    )
    if lock_hit is None:
        return
    kind, details = lock_hit
    if kind == "SESSION":
        raise ExamSessionLockedError(
            "You have an active exam session; previous submissions are temporarily locked.",
            details=details,
        )
    raise ExamSubmissionLockedError(
        "Previous submissions for this problem are temporarily locked while an exam is active.",
        details=details,
    )


def resolve_exam_editor_since(
    *,
    problem_id: int,
    locks: Sequence[ActiveExamBankLockDTO],
    session: ActiveExamSessionDTO | None = None,
) -> datetime | None:
    if session is not None and problem_id in session.allowed_problem_ids:
        return session.started_at
    matching_starts = [lock.start_time for lock in locks if problem_id in lock.exam_problem_ids]
    if matching_starts:
        return max(matching_starts, key=to_utc)
    return None
