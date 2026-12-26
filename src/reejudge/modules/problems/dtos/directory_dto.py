from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from reejudge.core.pagination import PageRequestDTO


@dataclass(frozen=True, slots=True)
class CourseProblemBlockDTO:
    usage_key: str
    course_id: str
    slug: str
    title: str
    chapter: str
    subchapter: str = ""


@dataclass(frozen=True, slots=True)
class ProblemDirectoryFilterDTO:
    problem_id: int | None = None
    exclude_problem_id: int | None = None
    has_active_bundle: bool | None = None
    title: str | None = None
    course: str | None = None
    chapter: str | None = None
    subchapter: str | None = None
    slug: str | None = None
    search: str | None = None
    limit: int = 20
    offset: int = 0
    page_request: PageRequestDTO | None = None

    def has_filters(self) -> bool:
        return any(
            value is not None and value != ""
            for value in (
                self.problem_id,
                self.exclude_problem_id,
                self.has_active_bundle,
                self.title,
                self.course,
                self.chapter,
                self.subchapter,
                self.slug,
                self.search,
            )
        )


@dataclass(frozen=True, slots=True)
class ProblemDirectoryItemDTO:
    problem_id: int
    title: str
    course_id: str
    chapter: str
    slug: str
    usage_key: str
    has_active_bundle: bool
    active_bundle_id: int | None
    mode: str
    grading_type: str
    scoring_style: str
    updated_at: datetime
    subchapter: str = ""
    bank_problem_id: int = 0
    shared_placement_count: int = 1
    is_setup_completed: bool = False


@dataclass(frozen=True, slots=True)
class ProblemDirectoryPageDTO:
    total_count: int
    results: tuple[ProblemDirectoryItemDTO, ...]


@dataclass(frozen=True, slots=True)
class ProblemDirectorySyncResultDTO:
    course_id: str
    synced_count: int
    created_count: int
    updated_count: int
    total_problems: int
