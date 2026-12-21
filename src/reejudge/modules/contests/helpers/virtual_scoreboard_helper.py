from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from reejudge.core.enums import ScoreboardView
from reejudge.modules.contests.dtos.contest_dto import (
    ContestDTO,
    ContestSubmissionRowDTO,
    LeaderboardDTO,
)
from reejudge.modules.contests.dtos.contest_v2_dto import ContestVirtualSessionDTO
from reejudge.modules.contests.helpers.leaderboard_helper import compute_leaderboard


def build_virtual_ghost_leaderboard(
    *,
    contest: ContestDTO,
    official_submissions: list[ContestSubmissionRowDTO],
    virtual_session: ContestVirtualSessionDTO,
    virtual_submissions: list[ContestSubmissionRowDTO],
    now: datetime,
) -> LeaderboardDTO:
    bounded_now = min(now, virtual_session.ends_at)
    elapsed = max(timedelta(0), bounded_now - virtual_session.started_at)
    ghost_cutoff = min(contest.end_time, contest.start_time + elapsed)

    ghost_rows = [
        row
        for row in official_submissions
        if row.user_id != virtual_session.user_id and row.submitted_at <= ghost_cutoff
    ]

    shifted_virtual = [
        replace(
            row,
            submitted_at=contest.start_time
            + max(timedelta(0), row.submitted_at - virtual_session.started_at),
        )
        for row in virtual_submissions
        if virtual_session.started_at <= row.submitted_at <= bounded_now
    ]

    board = compute_leaderboard(
        contest=contest,
        submissions=[*ghost_rows, *shifted_virtual],
        view=ScoreboardView.OFFICIAL,
        now=now,
    )
    marked_rows = tuple(
        replace(row, is_virtual=(row.user_id == virtual_session.user_id)) for row in board.rows
    )
    return replace(board, view="VIRTUAL", is_frozen=False, rows=marked_rows)
