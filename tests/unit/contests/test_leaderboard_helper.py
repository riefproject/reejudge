from __future__ import annotations

from datetime import UTC, datetime, timedelta

from reejudge.core.enums import GradingStatus, ScoreboardView, ScoringStyle, Verdict
from reejudge.modules.contests.dtos import (
    ContestDTO,
    ContestProblemItemDTO,
    ContestSubmissionRowDTO,
)
from reejudge.modules.contests.helpers import compute_leaderboard, resolve_scoreboard_view

BASE_TIME = datetime(2026, 12, 20, 8, 0, 0, tzinfo=UTC)


def _t(minutes: int) -> datetime:
    return BASE_TIME + timedelta(minutes=minutes)


def _make_contest(
    *,
    style: str = ScoringStyle.ICPC.value,
    penalty: int = 20,
    freeze_min: int | None = 120,
) -> ContestDTO:
    return ContestDTO(
        id=1,
        course_id="course-v1:Polban+CS101+2026",
        title="Contest 1",
        style=style,
        start_time=_t(0),
        end_time=_t(180),
        freeze_time=_t(freeze_min) if freeze_min is not None else None,
        wrong_submission_penalty_minutes=penalty,
        is_active=True,
        created_at=_t(-60),
        problems=(
            ContestProblemItemDTO(problem_id=101, alias="A", sort_order=0, max_score=100.0),
            ContestProblemItemDTO(problem_id=102, alias="B", sort_order=1, max_score=100.0),
        ),
    )


def test_icpc_ranking_penalty_ce_se_zero_and_last_accepted_tie_breaker() -> None:
    contest = _make_contest(style=ScoringStyle.ICPC.value, penalty=20, freeze_min=None)
    subs = [
        # User 1: CE + SE (0 penalty) + 1 WA (20 penalty) + AC at 10m -> total penalty 30.
        ContestSubmissionRowDTO(
            1, 101, 1, _t(2), GradingStatus.GRADED.value, Verdict.CE.value, 0.0
        ),
        ContestSubmissionRowDTO(
            2, 101, 1, _t(3), GradingStatus.GRADED.value, Verdict.SE.value, 0.0
        ),
        ContestSubmissionRowDTO(
            3, 101, 1, _t(5), GradingStatus.GRADED.value, Verdict.WA.value, 0.0
        ),
        ContestSubmissionRowDTO(
            4, 101, 1, _t(10), GradingStatus.GRADED.value, Verdict.AC.value, 100.0
        ),
        # User 2: AC at 30m (0 wrong) -> same penalty 30, later last_accepted_at (30m > 10m).
        ContestSubmissionRowDTO(
            5, 101, 2, _t(30), GradingStatus.GRADED.value, Verdict.AC.value, 100.0
        ),
        # Unregistered practice problem 999 -> must be ignored completely!
        ContestSubmissionRowDTO(
            6, 999, 2, _t(1), GradingStatus.GRADED.value, Verdict.AC.value, 100.0
        ),
    ]

    board = compute_leaderboard(
        contest=contest,
        submissions=subs,
        view=ScoreboardView.OFFICIAL,
        now=_t(60),
    )

    assert [r.user_id for r in board.rows] == [1, 2]
    assert board.rows[0].rank == 1
    assert board.rows[0].total_accepted == 1
    assert board.rows[0].total_penalty == 30
    assert board.rows[0].last_accepted_at == _t(10)
    assert board.rows[1].rank == 2
    assert board.rows[1].total_penalty == 30
    assert board.rows[1].last_accepted_at == _t(30)

    # With penalty=0, User 1 has penalty 10 < User 2 penalty 30.
    zero_pen = _make_contest(style=ScoringStyle.ICPC.value, penalty=0, freeze_min=None)
    board_zero = compute_leaderboard(
        contest=zero_pen,
        submissions=subs,
        view=ScoreboardView.OFFICIAL,
        now=_t(60),
    )
    assert board_zero.rows[0].total_penalty == 10
    assert board_zero.rows[1].total_penalty == 30


def test_ioi_ranking_and_last_affecting_at_tie_breaker() -> None:
    contest = _make_contest(style=ScoringStyle.IOI.value, freeze_min=None)
    subs = [
        # User 10 reaches 120.0 at t=25 (A=70 at t=10, B=50 at t=25; later B=50 at t=90 ignored).
        ContestSubmissionRowDTO(
            1, 101, 10, _t(10), GradingStatus.GRADED.value, Verdict.OK.value, 70.0
        ),
        ContestSubmissionRowDTO(
            2, 102, 10, _t(25), GradingStatus.GRADED.value, Verdict.OK.value, 50.0
        ),
        ContestSubmissionRowDTO(
            3, 102, 10, _t(90), GradingStatus.GRADED.value, Verdict.OK.value, 50.0
        ),
        # User 20 also reaches 120.0, but at t=40 -> loses tie-breaker to User 10!
        ContestSubmissionRowDTO(
            4, 101, 20, _t(40), GradingStatus.GRADED.value, Verdict.AC.value, 100.0
        ),
        ContestSubmissionRowDTO(
            5, 102, 20, _t(15), GradingStatus.GRADED.value, Verdict.OK.value, 20.0
        ),
    ]

    board = compute_leaderboard(
        contest=contest,
        submissions=subs,
        view=ScoreboardView.OFFICIAL,
        now=_t(100),
    )

    assert [r.user_id for r in board.rows] == [10, 20]
    assert board.rows[0].total_score == 120.0
    assert board.rows[0].last_affecting_at == _t(25)
    assert board.rows[1].total_score == 120.0
    assert board.rows[1].last_affecting_at == _t(40)


def test_freeze_time_hides_post_freeze_while_reflecting_rejudge_on_pre_freeze() -> None:
    contest = _make_contest(style=ScoringStyle.IOI.value, freeze_min=120)

    assert resolve_scoreboard_view(
        freeze_time=contest.freeze_time, now=_t(119), is_staff=False
    ) == (ScoreboardView.OFFICIAL)
    assert resolve_scoreboard_view(
        freeze_time=contest.freeze_time, now=_t(120), is_staff=False
    ) == (ScoreboardView.FROZEN)
    assert resolve_scoreboard_view(freeze_time=contest.freeze_time, now=_t(130), is_staff=True) == (
        ScoreboardView.OFFICIAL
    )

    # Pre-freeze submission was rejudged down to 60.0; post-freeze submission got 100.0 at t=140.
    subs = [
        ContestSubmissionRowDTO(
            1, 101, 10, _t(50), GradingStatus.GRADED.value, Verdict.OK.value, 60.0
        ),
        ContestSubmissionRowDTO(
            2, 101, 10, _t(140), GradingStatus.GRADED.value, Verdict.AC.value, 100.0
        ),
    ]

    frozen = compute_leaderboard(
        contest=contest,
        submissions=subs,
        view=ScoreboardView.FROZEN,
        now=_t(150),
    )
    official = compute_leaderboard(
        contest=contest,
        submissions=subs,
        view=ScoreboardView.OFFICIAL,
        now=_t(150),
    )

    assert frozen.is_frozen is True
    assert frozen.rows[0].total_score == 60.0
    assert official.is_frozen is False
    assert official.rows[0].total_score == 100.0


def test_ce_and_se_are_excluded_from_icpc_and_ioi_scoreboards() -> None:
    subs = [
        # User 1 submits only CE and SE -> must not appear on scoreboard at all.
        ContestSubmissionRowDTO(
            1, 101, 1, _t(5), GradingStatus.GRADED.value, Verdict.CE.value, 0.0
        ),
        ContestSubmissionRowDTO(
            2, 102, 1, _t(8), GradingStatus.GRADED.value, Verdict.SE.value, 0.0
        ),
        # User 2 gets AC on A and CE on B -> appears with B completely untouched (verdict=None).
        ContestSubmissionRowDTO(
            3, 101, 2, _t(10), GradingStatus.GRADED.value, Verdict.AC.value, 100.0
        ),
        ContestSubmissionRowDTO(
            4, 102, 2, _t(12), GradingStatus.GRADED.value, Verdict.CE.value, 0.0
        ),
    ]

    for style in (ScoringStyle.ICPC.value, ScoringStyle.IOI.value):
        contest = _make_contest(style=style, penalty=20, freeze_min=None)
        board = compute_leaderboard(
            contest=contest,
            submissions=subs,
            view=ScoreboardView.OFFICIAL,
            now=_t(60),
        )
        assert [row.user_id for row in board.rows] == [2]
        cell_b = board.rows[0].problem_cells[1]
        assert cell_b.alias == "B"
        assert cell_b.verdict is None
        assert cell_b.wrong_attempts_before_ac == 0
        assert cell_b.score == 0.0
