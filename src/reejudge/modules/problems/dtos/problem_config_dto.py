from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime

from reejudge.core.enums import GradingEditScope, ProblemGradingType, StatementFormat
from reejudge.core.types import UNSET, MaybeUnset


@dataclass(frozen=True, slots=True)
class GradingTestCasePlanDTO:
    input: str
    output: str
    subtask_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class GradingTestGroupPlanDTO:
    id: int
    test_cases: tuple[GradingTestCasePlanDTO, ...] = ()


@dataclass(frozen=True, slots=True)
class ProblemGradingPlanDTO:
    test_data: tuple[GradingTestGroupPlanDTO, ...] = ()
    subtask_points: tuple[float, ...] = ()
    custom_scorer_file: str = ""
    communicator_file: str = ""


@dataclass(frozen=True, slots=True)
class UpdateGradingPlanDTO:
    test_data: MaybeUnset[tuple[GradingTestGroupPlanDTO, ...]] = UNSET
    subtask_points: MaybeUnset[tuple[float, ...]] = UNSET
    custom_scorer_file: MaybeUnset[str] = UNSET
    communicator_file: MaybeUnset[str] = UNSET

    def has_any(self) -> bool:
        return any(getattr(self, item.name) is not UNSET for item in fields(self))


@dataclass(frozen=True, slots=True)
class AutoPopulatePlanDTO:
    test_data: tuple[GradingTestGroupPlanDTO, ...] = ()
    subtask_points: tuple[float, ...] = ()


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
    is_setup_completed: bool = False
    starter_code: dict[str, str] = field(default_factory=dict)
    grading_type: str = ProblemGradingType.BATCH.value
    title: str = ""
    chapter: str = ""
    bank_problem_id: int = 0
    default_grading_spec_id: int = 0
    effective_grading_spec_id: int = 0
    is_grading_overridden: bool = False
    shared_placement_count: int = 1
    statement_format: str = StatementFormat.MARKDOWN.value
    statement_source: str = ""
    statement_html: str = ""
    test_data: tuple[GradingTestGroupPlanDTO, ...] = ()
    subtask_points: tuple[float, ...] = ()
    custom_scorer_file: str = ""
    communicator_file: str = ""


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
    is_setup_completed: bool = False
    starter_code: dict[str, str] = field(default_factory=dict)
    grading_type: str = ProblemGradingType.BATCH.value
    title: str = ""
    chapter: str = ""
    bank_problem_id: int = 0
    is_grading_overridden: bool = False
    time_limit_ms: int = 2000
    memory_limit_kb: int = 262144
    statement_format: str = StatementFormat.MARKDOWN.value
    statement_html: str = ""
    test_data: tuple[GradingTestGroupPlanDTO, ...] = ()
    subtask_points: tuple[float, ...] = ()
    custom_scorer_file: str = ""
    communicator_file: str = ""


@dataclass(frozen=True, slots=True)
class UpdateProblemConfigDTO:
    slug: MaybeUnset[str] = UNSET
    title: MaybeUnset[str] = UNSET
    chapter: MaybeUnset[str] = UNSET
    statement_format: MaybeUnset[str] = UNSET
    statement_source: MaybeUnset[str] = UNSET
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
    is_setup_completed: MaybeUnset[bool] = UNSET
    grading_edit_scope: str = GradingEditScope.AUTO.value
    grading_plan: UpdateGradingPlanDTO | None = None

    def provided_changes(self) -> dict[str, object]:
        return {
            item.name: value
            for item in fields(self)
            if item.name not in ("grading_plan", "grading_edit_scope")
            and (value := getattr(self, item.name)) is not UNSET
        }


@dataclass(frozen=True, slots=True)
class MaskedVerdictDTO:
    verdict: str | None
    raw_score: float | None
    details_json: dict[str, object] | None
    is_masked: bool
