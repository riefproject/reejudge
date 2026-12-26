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

    def get_exam_window_block(
        self,
        problem_id: int,
        *,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> ExamWindowBlockDTO | None: ...
