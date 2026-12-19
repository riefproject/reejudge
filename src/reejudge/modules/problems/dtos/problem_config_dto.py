from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class ProblemConfigDTO:
    id: int
    usage_key: str
    course_id: str
    slug: str
    active_bundle_id: int | None
    mode: str
    scoring_style: str
    grading_policy: str
    checker_type: str
    float_epsilon: float | None
    time_limit_ms: int
    memory_limit_kb: int
    allowed_languages: tuple[str, ...]
    max_score: float
    completion_threshold: float
    max_attempts: int | None
    allow_custom_run: bool
    show_correctness: str
    due_date: datetime | None
    reject_late_submissions: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ProblemSummaryDTO:
    problem_id: int
    usage_key: str
    course_id: str
    slug: str
    has_active_bundle: bool
    mode: str
    scoring_style: str
    allowed_languages: tuple[str, ...]
    allow_custom_run: bool
    max_score: float
    due_date: datetime | None


@dataclass(frozen=True, slots=True)
class UpdateProblemConfigDTO:
    slug: str | None = None
    mode: str | None = None
    scoring_style: str | None = None
    grading_policy: str | None = None
    checker_type: str | None = None
    float_epsilon: float | None = None
    time_limit_ms: int | None = None
    memory_limit_kb: int | None = None
    allowed_languages: tuple[str, ...] | None = None
    max_score: float | None = None
    completion_threshold: float | None = None
    max_attempts: int | None = None
    allow_custom_run: bool | None = None
    show_correctness: str | None = None
    due_date: datetime | None = None
    reject_late_submissions: bool | None = None
    provided_fields: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class MaskedVerdictDTO:
    verdict: str | None
    raw_score: float | None
    details_json: dict[str, object] | None
    is_masked: bool
