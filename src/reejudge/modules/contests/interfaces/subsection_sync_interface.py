from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class SubsectionSnapshotDTO:
    usage_key: str
    course_id: str
    chapter_title: str
    display_name: str
    format: str
    graded: bool
    start: datetime | None
    due: datetime | None
    is_time_limited: bool = False
    default_time_limit_minutes: int | None = None
    is_proctored_exam: bool = False
    is_practice_exam: bool = False
    hide_after_due: bool = False
    is_exam_like: bool = False
    exam_signals: tuple[str, ...] = ()
    problem_usage_keys: tuple[str, ...] = ()


class CourseSubsectionSyncPort(Protocol):
    def list_course_subsections(self, course_id: str) -> list[SubsectionSnapshotDTO]: ...

    def get_subsection_snapshot(
        self,
        subsection_usage_key: str,
    ) -> SubsectionSnapshotDTO | None: ...

    def get_subsection_for_problem(
        self,
        problem_usage_key: str,
    ) -> SubsectionSnapshotDTO | None: ...

    def update_subsection_schedule(
        self,
        subsection_usage_key: str,
        *,
        start: datetime,
        due: datetime,
        user_id: int | None = None,
    ) -> bool: ...
