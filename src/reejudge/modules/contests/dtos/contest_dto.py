from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from reejudge.core.enums import ScoreboardVisibility
from reejudge.core.types import UNSET, MaybeUnset


@dataclass(frozen=True, slots=True)
class ContestProblemEntryInputDTO:
    problem_id: int
    alias: str
    sort_order: int = 0


@dataclass(frozen=True, slots=True)
class ContestProblemItemDTO:
    problem_id: int
    alias: str
    sort_order: int
    max_score: float
    problem_title: str = ""
    chapter: str = ""
    subchapter: str = ""
    grading_type: str = "BATCH"
    allow_custom_run: bool = True


@dataclass(frozen=True, slots=True)
class ContestDTO:
    id: int
    course_id: str
    title: str
    style: str
    start_time: datetime
    end_time: datetime
    freeze_time: datetime | None
    wrong_submission_penalty_minutes: int
    is_active: bool
    created_at: datetime
    problems: tuple[ContestProblemItemDTO, ...] = ()
    unfrozen_at: datetime | None = None
    allow_virtual: bool = False
    allowed_languages: tuple[str, ...] = ()
    bound_subsection_usage_key: str | None = None
    enforce_exam_window: bool = False
    isolate_exam_session: bool = False
    strict_tab_focus: bool = False
    max_tab_switches: int = 3
    tab_switch_grace_seconds: int = 5
    allow_custom_run_override: bool | None = None
    scoreboard_visibility: str = ScoreboardVisibility.PUBLIC.value


@dataclass(frozen=True, slots=True)
class CreateContestInputDTO:
    course_id: str
    title: str
    style: str
    start_time: datetime | None = None
    end_time: datetime | None = None
    freeze_time: datetime | None = None
    wrong_submission_penalty_minutes: int = 20
    is_active: bool = True
    allow_virtual: bool = False
    allowed_languages: tuple[str, ...] = ()
    bound_subsection_usage_key: str | None = None
    enforce_exam_window: bool | None = None
    isolate_exam_session: bool | None = None
    strict_tab_focus: bool = False
    max_tab_switches: int = 3
    tab_switch_grace_seconds: int = 5
    allow_custom_run_override: bool | None = None
    scoreboard_visibility: str = ScoreboardVisibility.PUBLIC.value
    problems: tuple[ContestProblemEntryInputDTO, ...] = ()
    actor_user_id: int | None = None


@dataclass(frozen=True, slots=True)
class UpdateContestInputDTO:
    title: MaybeUnset[str] = UNSET
    style: MaybeUnset[str] = UNSET
    start_time: MaybeUnset[datetime] = UNSET
    end_time: MaybeUnset[datetime] = UNSET
    freeze_time: MaybeUnset[datetime | None] = UNSET
    wrong_submission_penalty_minutes: MaybeUnset[int] = UNSET
    is_active: MaybeUnset[bool] = UNSET
    allow_virtual: MaybeUnset[bool] = UNSET
    allowed_languages: MaybeUnset[tuple[str, ...]] = UNSET
    bound_subsection_usage_key: MaybeUnset[str | None] = UNSET
    enforce_exam_window: MaybeUnset[bool] = UNSET
    isolate_exam_session: MaybeUnset[bool] = UNSET
    strict_tab_focus: MaybeUnset[bool] = UNSET
    max_tab_switches: MaybeUnset[int] = UNSET
    tab_switch_grace_seconds: MaybeUnset[int] = UNSET
    allow_custom_run_override: MaybeUnset[bool | None] = UNSET
    scoreboard_visibility: MaybeUnset[str] = UNSET
    problems: MaybeUnset[tuple[ContestProblemEntryInputDTO, ...]] = UNSET
    actor_user_id: int | None = None


@dataclass(frozen=True, slots=True)
class ExamSessionAdminItemDTO:
    contest_id: int
    contest_title: str
    course_id: str
    user_id: int
    username: str
    participant_name: str
    started_at: datetime
    ends_at: datetime
    finished_at: datetime | None
    strict_tab_focus: bool
    max_tab_switches: int
    tab_switch_grace_seconds: int
    tab_violation_count: int
    last_violation_at: datetime | None
    finish_reason: str


@dataclass(frozen=True, slots=True)
class CourseSubsectionSummaryDTO:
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
    problem_ids: tuple[int, ...] = ()
    bound_contest_id: int | None = None
    bound_contest_title: str | None = None


@dataclass(frozen=True, slots=True)
class ContestSubmissionRowDTO:
    submission_id: int
    problem_id: int
    user_id: int
    submitted_at: datetime
    status: str
    verdict: str | None
    raw_score: float | None


@dataclass(frozen=True, slots=True)
class LeaderboardProblemCellDTO:
    problem_id: int
    alias: str
    verdict: str | None
    score: float
    is_accepted: bool
    wrong_attempts_before_ac: int
    accepted_penalty_minutes: int | None
    is_first_to_solve: bool = False
    pending_attempts: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "problem_id": self.problem_id,
            "alias": self.alias,
            "verdict": self.verdict,
            "score": self.score,
            "is_accepted": self.is_accepted,
            "wrong_attempts_before_ac": self.wrong_attempts_before_ac,
            "accepted_penalty_minutes": self.accepted_penalty_minutes,
            "is_first_to_solve": self.is_first_to_solve,
            "pending_attempts": self.pending_attempts,
        }


@dataclass(frozen=True, slots=True)
class LeaderboardRowDTO:
    rank: int
    user_id: int
    total_accepted: int
    total_penalty: int
    total_score: float
    last_accepted_at: datetime | None
    last_affecting_at: datetime | None
    problem_cells: tuple[LeaderboardProblemCellDTO, ...]
    is_virtual: bool = False
    username: str = ""
    participant_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "user_id": self.user_id,
            "username": self.username,
            "participant_name": self.participant_name,
            "total_accepted": self.total_accepted,
            "total_penalty": self.total_penalty,
            "total_score": self.total_score,
            "is_virtual": self.is_virtual,
            "last_accepted_at": (
                self.last_accepted_at.isoformat() if self.last_accepted_at is not None else None
            ),
            "last_affecting_at": (
                self.last_affecting_at.isoformat() if self.last_affecting_at is not None else None
            ),
            "problem_cells": [cell.to_dict() for cell in self.problem_cells],
        }


@dataclass(frozen=True, slots=True)
class LeaderboardDTO:
    contest_id: int
    course_id: str
    title: str
    style: str
    view: str
    is_frozen: bool
    generated_at: datetime
    problems: tuple[ContestProblemItemDTO, ...]
    rows: tuple[LeaderboardRowDTO, ...]

    def to_cache_dict(self) -> dict[str, Any]:
        return {
            "contest_id": self.contest_id,
            "course_id": self.course_id,
            "title": self.title,
            "style": self.style,
            "view": self.view,
            "is_frozen": self.is_frozen,
            "generated_at": self.generated_at.isoformat(),
            "problems": [
                {
                    "problem_id": p.problem_id,
                    "alias": p.alias,
                    "sort_order": p.sort_order,
                    "max_score": p.max_score,
                    "problem_title": p.problem_title,
                    "chapter": p.chapter,
                    "subchapter": p.subchapter,
                }
                for p in self.problems
            ],
            "rows": [row.to_dict() for row in self.rows],
        }
