from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime

from reejudge.core.enums import ProblemGradingType
from reejudge.core.types import UNSET, MaybeUnset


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
    starter_code: dict[str, str] = field(default_factory=dict)
    grading_type: str = ProblemGradingType.BATCH.value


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
    starter_code: dict[str, str] = field(default_factory=dict)
    grading_type: str = ProblemGradingType.BATCH.value


@dataclass(frozen=True, slots=True)
class UpdateProblemConfigDTO:
    slug: MaybeUnset[str] = UNSET
    mode: MaybeUnset[str] = UNSET
    grading_type: MaybeUnset[str] = UNSET
    scoring_style: MaybeUnset[str] = UNSET
    grading_policy: MaybeUnset[str] = UNSET
    checker_type: MaybeUnset[str] = UNSET
    float_epsilon: MaybeUnset[float | None] = UNSET
    time_limit_ms: MaybeUnset[int] = UNSET
    memory_limit_kb: MaybeUnset[int] = UNSET
    allowed_languages: MaybeUnset[tuple[str, ...]] = UNSET
    starter_code: MaybeUnset[dict[str, str]] = UNSET
    max_score: MaybeUnset[float] = UNSET
    completion_threshold: MaybeUnset[float] = UNSET
    max_attempts: MaybeUnset[int | None] = UNSET
    allow_custom_run: MaybeUnset[bool] = UNSET
    show_correctness: MaybeUnset[str] = UNSET
    due_date: MaybeUnset[datetime | None] = UNSET
    reject_late_submissions: MaybeUnset[bool] = UNSET

    def provided_changes(self) -> dict[str, object]:
        return {
            item.name: value
            for item in fields(self)
            if (value := getattr(self, item.name)) is not UNSET
        }


@dataclass(frozen=True, slots=True)
class MaskedVerdictDTO:
    verdict: str | None
    raw_score: float | None
    details_json: dict[str, object] | None
    is_masked: bool
