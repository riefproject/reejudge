from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ExamWindowBlockDTO:
    reason: str  # "NOT_STARTED" | "ENDED"
    contest_id: int
    contest_title: str
    start_time: datetime
    end_time: datetime


@dataclass(frozen=True, slots=True)
class ActiveExamBankLockDTO:
    contest_id: int
    contest_title: str
    start_time: datetime
    end_time: datetime
    exam_problem_ids: frozenset[int]
    exam_bank_problem_ids: frozenset[int]


@dataclass(frozen=True, slots=True)
class ActiveExamSessionDTO:
    contest_id: int
    contest_title: str
    course_id: str
    user_id: int
    started_at: datetime
    ends_at: datetime
    allowed_problem_ids: frozenset[int]
    allowed_bank_problem_ids: frozenset[int]
    finished_at: datetime | None = None
    bound_subsection_usage_key: str | None = None
    allowed_problem_usage_keys: frozenset[str] = frozenset()
    strict_tab_focus: bool = False
    max_tab_switches: int = 3
    tab_switch_grace_seconds: int = 5
    tab_violation_count: int = 0
    last_violation_at: datetime | None = None
    finish_reason: str = ""


class ContestContextResolverPort(Protocol):
    def get_active_contest_end_time(self, problem_id: int) -> datetime | None: ...

    def get_effective_allowed_languages(
        self,
        problem_id: int,
        *,
        user_id: int | None = None,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> tuple[str, ...] | None: ...

    def get_effective_allow_custom_run(
        self,
        problem_id: int,
        *,
        user_id: int | None = None,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> bool | None: ...

    def get_exam_window_block(
        self,
        problem_id: int,
        *,
        contest_id: int | None = None,
        user_id: int | None = None,
        now: datetime | None = None,
    ) -> ExamWindowBlockDTO | None: ...

    def list_active_exam_bank_locks(
        self,
        *,
        now: datetime | None = None,
    ) -> list[ActiveExamBankLockDTO]: ...

    def get_active_exam_session(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None: ...

    def activate_or_get_exam_session(
        self,
        user_id: int,
        problem_id: int,
        *,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None: ...

    def activate_exam_session_for_subsection(
        self,
        user_id: int,
        subsection_usage_key: str,
        *,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None: ...
