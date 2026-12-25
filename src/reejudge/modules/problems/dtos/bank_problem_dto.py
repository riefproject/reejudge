from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import BinaryIO

from reejudge.core.enums import (
    BankProblemVisibility,
    CheckerType,
    ProblemGradingType,
    ScoringStyle,
    StatementFormat,
)
from reejudge.core.pagination import PageRequestDTO
from reejudge.core.types import UNSET, MaybeUnset
from reejudge.modules.problems.dtos.problem_config_dto import (
    GradingTestGroupPlanDTO,
    UpdateGradingPlanDTO,
)


@dataclass(frozen=True, slots=True)
class GradingSpecDTO:
    id: int
    label: str
    active_bundle_id: int | None
    grading_type: str
    scoring_style: str
    checker_type: str
    float_epsilon: float | None
    time_limit_ms: int
    memory_limit_kb: int
    allowed_languages: tuple[str, ...]
    starter_code: dict[str, str]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class UpdateGradingSpecDTO:
    label: MaybeUnset[str] = UNSET
    grading_type: MaybeUnset[str] = UNSET
    scoring_style: MaybeUnset[str] = UNSET
    checker_type: MaybeUnset[str] = UNSET
    float_epsilon: MaybeUnset[float | None] = UNSET
    time_limit_ms: MaybeUnset[int] = UNSET
    memory_limit_kb: MaybeUnset[int] = UNSET
    allowed_languages: MaybeUnset[tuple[str, ...]] = UNSET
    starter_code: MaybeUnset[dict[str, str]] = UNSET

    def provided_changes(self) -> dict[str, object]:
        return {
            item.name: value
            for item in fields(self)
            if (value := getattr(self, item.name)) is not UNSET
        }


@dataclass(frozen=True, slots=True)
class BankProblemPlacementSummaryDTO:
    problem_id: int
    usage_key: str
    course_id: str
    chapter: str
    title: str
    is_grading_overridden: bool


@dataclass(frozen=True, slots=True)
class BankProblemAssetDTO:
    id: int
    bank_problem_id: int
    filename: str
    content_type: str
    size_bytes: int
    url: str
    uploaded_by_user_id: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class BankProblemAssetDownloadDTO:
    filename: str
    content_type: str
    size_bytes: int
    stream: BinaryIO


@dataclass(frozen=True, slots=True)
class BankProblemDTO:
    id: int
    slug: str
    title: str
    statement_format: str
    statement_source: str
    statement_html: str
    default_grading_spec: GradingSpecDTO
    forked_from_id: int | None
    owner_user_id: int
    visibility: str
    placement_count: int
    created_at: datetime
    updated_at: datetime
    placements: tuple[BankProblemPlacementSummaryDTO, ...] = ()
    assets: tuple[BankProblemAssetDTO, ...] = ()
    can_edit: bool = False
    test_data: tuple[GradingTestGroupPlanDTO, ...] = ()
    subtask_points: tuple[float, ...] = ()
    custom_scorer_file: str = ""
    communicator_file: str = ""


@dataclass(frozen=True, slots=True)
class BankProblemListItemDTO:
    id: int
    slug: str
    title: str
    statement_format: str
    grading_type: str
    scoring_style: str
    time_limit_ms: int
    memory_limit_kb: int
    has_active_bundle: bool
    active_bundle_id: int | None
    owner_user_id: int
    visibility: str
    placement_count: int
    forked_from_id: int | None
    can_edit: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class BankProblemFilterDTO:
    search: str | None = None
    visibility: str | None = None
    grading_type: str | None = None
    owner_only: bool = False
    has_active_bundle: bool | None = None
    page_request: PageRequestDTO | None = None


@dataclass(frozen=True, slots=True)
class BankProblemPageDTO:
    total_count: int
    results: tuple[BankProblemListItemDTO, ...]


@dataclass(frozen=True, slots=True)
class CreateBankProblemDTO:
    slug: str
    title: str
    owner_user_id: int
    statement_format: str = StatementFormat.MARKDOWN.value
    statement_source: str = ""
    visibility: str = BankProblemVisibility.SHARED_STAFF.value
    grading_type: str = ProblemGradingType.BATCH.value
    scoring_style: str = ScoringStyle.IOI.value
    checker_type: str = CheckerType.DIFF.value
    float_epsilon: float | None = None
    time_limit_ms: int = 2000
    memory_limit_kb: int = 262144
    allowed_languages: tuple[str, ...] = ("C", "CPP20", "PY312")
    starter_code: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class UpdateBankProblemDTO:
    slug: MaybeUnset[str] = UNSET
    title: MaybeUnset[str] = UNSET
    statement_format: MaybeUnset[str] = UNSET
    statement_source: MaybeUnset[str] = UNSET
    visibility: MaybeUnset[str] = UNSET
    default_grading_spec: UpdateGradingSpecDTO | None = None
    grading_plan: UpdateGradingPlanDTO | None = None
