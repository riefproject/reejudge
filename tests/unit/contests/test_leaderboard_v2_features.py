from __future__ import annotations

from datetime import UTC, datetime, timedelta

from reejudge.core.enums import GradingStatus, ScoreboardView, ScoringStyle, Verdict
from reejudge.modules.contests.dtos.contest_dto import (
    ContestDTO,
    ContestProblemItemDTO,
    ContestSubmissionRowDTO,
)
from reejudge.modules.contests.helpers.export_helper import (
    export_leaderboard_csv,
    export_leaderboard_json,
    sanitize_csv_cell,
)
from reejudge.modules.contests.helpers.leaderboard_helper import (
    compute_leaderboard,
    resolve_scoreboard_view,
)


def test_first_to_solve_and_frozen_pending_counts_and_unfreeze() -> None:
    t0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    freeze = t0 + timedelta(hours=1)
    contest = ContestDTO(
        id=1,
        course_id="course-v1:P+C+1",
        title="Freeze Test",
        style=ScoringStyle.ICPC.value,
        start_time=t0,
        end_time=t0 + timedelta(hours=2),
        freeze_time=freeze,
        wrong_submission_penalty_minutes=20,
        is_active=True,
        created_at=t0,
        problems=(
            ContestProblemItemDTO(problem_id=10, alias="A", sort_order=0, max_score=100.0),
            ContestProblemItemDTO(problem_id=20, alias="B", sort_order=1, max_score=100.0),
        ),
    )
    subs = [
        # Pre-freeze: user 1 solves A at +15m, user 2 solves A at +20m
        ContestSubmissionRowDTO(
            1,
            10,
            1,
            t0 + timedelta(minutes=15),
            GradingStatus.GRADED.value,
            Verdict.AC.value,
            100.0,
        ),
        ContestSubmissionRowDTO(
            2,
            10,
            2,
            t0 + timedelta(minutes=20),
            GradingStatus.GRADED.value,
            Verdict.AC.value,
            100.0,
        ),
        # Post-freeze: user 2 submits B twice (should be pending_attempts=2, not leaked as AC)
        ContestSubmissionRowDTO(
            3,
            20,
            2,
            freeze + timedelta(minutes=5),
            GradingStatus.GRADED.value,
            Verdict.WA.value,
            0.0,
        ),
        ContestSubmissionRowDTO(
            4,
            20,
            2,
            freeze + timedelta(minutes=10),
            GradingStatus.GRADED.value,
            Verdict.AC.value,
            100.0,
        ),
    ]

    assert (
        resolve_scoreboard_view(
            freeze_time=freeze, now=freeze + timedelta(minutes=15), is_staff=False
        )
        == ScoreboardView.FROZEN
    )
    assert (
        resolve_scoreboard_view(
            freeze_time=freeze,
            now=freeze + timedelta(minutes=15),
            is_staff=False,
            unfrozen_at=freeze + timedelta(minutes=12),
        )
        == ScoreboardView.OFFICIAL
    )

    frozen_board = compute_leaderboard(
        contest=contest,
        submissions=subs,
        view=ScoreboardView.FROZEN,
        now=freeze + timedelta(minutes=15),
    )
    by_uid = {r.user_id: r for r in frozen_board.rows}
    assert by_uid[1].problem_cells[0].is_first_to_solve is True
    assert by_uid[2].problem_cells[0].is_first_to_solve is False
    assert by_uid[2].problem_cells[1].is_accepted is False
    assert by_uid[2].problem_cells[1].pending_attempts == 2

    official_board = compute_leaderboard(
        contest=contest,
        submissions=subs,
        view=ScoreboardView.OFFICIAL,
        now=freeze + timedelta(minutes=15),
    )
    by_uid_off = {r.user_id: r for r in official_board.rows}
    assert by_uid_off[2].problem_cells[1].is_accepted is True
    assert by_uid_off[2].problem_cells[1].is_first_to_solve is True
    assert by_uid_off[2].problem_cells[1].pending_attempts == 0


def test_csv_export_neutralizes_formula_injection_and_json_roundtrips() -> None:
    assert sanitize_csv_cell("=CMD()") == "'=CMD()"
    assert sanitize_csv_cell("+SUM(A1)") == "'+SUM(A1)"
    assert sanitize_csv_cell("-2") == "'-2"
    assert sanitize_csv_cell("@evil") == "'@evil"
    assert sanitize_csv_cell("AC (15)") == "AC (15)"

    t0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    contest = ContestDTO(
        id=2,
        course_id="course-v1:P+C+1",
        title="Export Test",
        style=ScoringStyle.ICPC.value,
        start_time=t0,
        end_time=t0 + timedelta(hours=1),
        freeze_time=None,
        wrong_submission_penalty_minutes=20,
        is_active=True,
        created_at=t0,
        problems=(ContestProblemItemDTO(problem_id=10, alias="=A", sort_order=0, max_score=100.0),),
    )
    board = compute_leaderboard(
        contest=contest,
        submissions=[
            ContestSubmissionRowDTO(
                1,
                10,
                7,
                t0 + timedelta(minutes=5),
                GradingStatus.GRADED.value,
                Verdict.WA.value,
                0.0,
            )
        ],
        view=ScoreboardView.OFFICIAL,
        now=t0 + timedelta(minutes=10),
    )
    csv_out = export_leaderboard_csv(board)
    assert "'=A" in csv_out
    assert "'-1" in csv_out
    json_out = export_leaderboard_json(board)
    assert '"contest_id": 2' in json_out
