from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class ContestVirtualSessionDTO:
    id: int
    contest_id: int
    user_id: int
    started_at: datetime
    ends_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ContestClarificationDTO:
    id: int
    contest_id: int
    problem_id: int | None
    author_user_id: int
    question: str
    answer: str
    is_broadcast: bool
    answered_by_user_id: int | None
    answered_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CreateClarificationInputDTO:
    contest_id: int
    author_user_id: int
    question: str
    problem_id: int | None = None


@dataclass(frozen=True, slots=True)
class AnswerClarificationInputDTO:
    clarification_id: int
    contest_id: int
    answered_by_user_id: int
    answer: str
    is_broadcast: bool = False
