from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from reejudge.core.pagination import PageRequestDTO


@dataclass(frozen=True, slots=True)
class SubmitCodeInputDTO:
    problem_id: int
    course_id: str
    user_id: int
    language: str
    source_code: str
    is_staff: bool = False
    xblock_due_date: datetime | None = None
    contest_id: int | None = None


@dataclass(frozen=True, slots=True)
class SubmitCodeOutputDTO:
    submission_id: int
    grading_run_id: int
    job_id: str
    status: str
    is_late: bool
    submitted_at: datetime


@dataclass(frozen=True, slots=True)
class CustomRunInputDTO:
    problem_id: int
    user_id: int
    language: str
    source_code: str
    custom_input: str = ""
    contest_id: int | None = None
    is_staff: bool = False


@dataclass(frozen=True, slots=True)
class CustomRunOutputDTO:
    custom_run_id: int
    job_id: str
    status: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SubmissionRecordDTO:
    submission_id: int
    problem_id: int
    course_id: str
    user_id: int
    language: str
    is_late: bool
    is_staff_submission: bool
    submitted_at: datetime
    grading_run_id: int | None
    job_id: str | None
    bundle_id: int | None
    run_no: int | None
    status: str | None
    verdict: str | None
    raw_score: float | None
    max_time_ms: int | None
    max_memory_kb: int | None
    details_json: dict[str, Any] | None
    graded_at: datetime | None
    source_code: str | None = None
    problem_title: str = ""
    problem_slug: str = ""
    chapter: str = ""
    subchapter: str = ""
    username: str = ""
    bank_problem_id: int | None = None


@dataclass(frozen=True, slots=True)
class SubmissionStatusDTO:
    submission_id: int
    grading_run_id: int
    job_id: str
    problem_id: int
    course_id: str
    user_id: int
    language: str
    status: str
    verdict: str | None
    raw_score: float | None
    max_time_ms: int | None
    max_memory_kb: int | None
    details_json: dict[str, Any] | None
    is_late: bool
    is_masked: bool
    submitted_at: datetime
    graded_at: datetime | None


@dataclass(frozen=True, slots=True)
class CustomRunStatusDTO:
    custom_run_id: int
    job_id: str
    problem_id: int
    user_id: int
    language: str
    status: str
    verdict: str | None
    time_ms: int | None
    memory_kb: int | None
    compile_output: str
    stdout_text: str
    stderr_text: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PendingCustomRunRecordDTO:
    custom_run_id: int
    job_id: str
    problem_id: int
    user_id: int
    language: str
    source_code: str
    custom_input: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SubmissionHistoryItemDTO:
    submission_id: int
    problem_id: int
    course_id: str
    user_id: int
    language: str
    status: str
    verdict: str | None
    raw_score: float | None
    max_time_ms: int | None
    max_memory_kb: int | None
    is_late: bool
    is_staff_submission: bool
    is_masked: bool
    submitted_at: datetime
    graded_at: datetime | None
    source_code: str | None = None
    details_json: dict[str, Any] | None = None
    problem_title: str = ""
    problem_slug: str = ""
    chapter: str = ""
    subchapter: str = ""
    username: str = ""
    bank_problem_id: int | None = None


@dataclass(frozen=True, slots=True)
class RejudgeResultDTO:
    submission_id: int
    grading_run_id: int
    run_no: int
    job_id: str
    status: str


@dataclass(frozen=True, slots=True)
class BulkRejudgeResultDTO:
    problem_id: int
    total_rejudged: int
    grading_run_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class AdminSubmissionFilterDTO:
    problem_id: int | None = None
    user_id: int | None = None
    status: str | None = None
    verdict: str | None = None
    title: str | None = None
    course: str | None = None
    chapter: str | None = None
    subchapter: str | None = None
    slug: str | None = None
    username: str | None = None
    search: str | None = None
    include_source: bool = False
    limit: int = 50
    offset: int = 0
    page_request: PageRequestDTO | None = None


@dataclass(frozen=True, slots=True)
class AdminSubmissionPageDTO:
    total_count: int
    results: tuple[SubmissionHistoryItemDTO, ...]


@dataclass(frozen=True, slots=True)
class UserScoreSnapshotDTO:
    id: int
    problem_id: int
    user_id: int
    effective_score: float
    max_score: float
    official_attempt_count: int
