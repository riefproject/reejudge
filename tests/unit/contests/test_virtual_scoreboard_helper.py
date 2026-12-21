from __future__ import annotations

from datetime import UTC, datetime, timedelta

from reejudge.core.enums import GradingStatus, ScoringStyle, Verdict
from reejudge.modules.contests.dtos.contest_dto import (
    ContestDTO,
    ContestProblemItemDTO,
    ContestSubmissionRowDTO,
)
from reejudge.modules.contests.dtos.contest_v2_dto import ContestVirtualSessionDTO
from reejudge.modules.contests.helpers.virtual_scoreboard_helper import (
    build_virtual_ghost_leaderboard,
)


def test_virtual_ghost_leaderboard_projects_relative_time_and_marks_virtual() -> None:
    t0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    contest = ContestDTO(
        id=1,
        course_id="course-v1:P+C+1",
        title="Ghost Test",
        style=ScoringStyle.ICPC.value,
        start_time=t0,
        end_time=t0 + timedelta(hours=2),
        freeze_time=None,
        wrong_submission_penalty_minutes=20,
        is_active=True,
        created_at=t0,
        allow_virtual=True,
        problems=(ContestProblemItemDTO(problem_id=10, alias="A", sort_order=0, max_score=100.0),),
    )
    official_subs = [
        # Official user 50 solved at +10 min
        ContestSubmissionRowDTO(
            1,
            10,
            50,
            t0 + timedelta(minutes=10),
            GradingStatus.GRADED.value,
            Verdict.AC.value,
            100.0,
        ),
        # Official user 60 solved at +50 min (should be hidden at virtual +20 min)
        ContestSubmissionRowDTO(
            2,
            10,
            60,
            t0 + timedelta(minutes=50),
            GradingStatus.GRADED.value,
            Verdict.AC.value,
            100.0,
        ),
    ]
    v_start = t0 + timedelta(days=1)
    session = ContestVirtualSessionDTO(
        id=9,
        contest_id=1,
        user_id=99,
        started_at=v_start,
        ends_at=v_start + timedelta(hours=2),
        created_at=v_start,
    )
    virtual_subs = [
        ContestSubmissionRowDTO(
            3,
            10,
            99,
            v_start + timedelta(minutes=15),
            GradingStatus.GRADED.value,
            Verdict.AC.value,
            100.0,
        ),
    ]

    board = build_virtual_ghost_leaderboard(
        contest=contest,
        official_submissions=official_subs,
        virtual_session=session,
        virtual_submissions=virtual_subs,
        now=v_start + timedelta(minutes=20),
    )
    assert board.view == "VIRTUAL"
    assert [row.user_id for row in board.rows] == [50, 99]
    assert board.rows[0].is_virtual is False
    assert board.rows[1].is_virtual is True
    assert board.rows[1].total_penalty == 15
