from __future__ import annotations

import csv
import io
import json

from reejudge.core.enums import ScoringStyle
from reejudge.modules.contests.dtos.contest_dto import LeaderboardDTO, LeaderboardProblemCellDTO

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: object) -> str:
    text = str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def _format_problem_cell(style: str, cell: LeaderboardProblemCellDTO) -> str:
    if style == ScoringStyle.ICPC.value:
        if cell.is_accepted:
            marker = "*" if cell.is_first_to_solve else ""
            return f"AC{marker} ({cell.accepted_penalty_minutes or 0})"
        if cell.pending_attempts > 0:
            return f"?{cell.pending_attempts}"
        if cell.wrong_attempts_before_ac > 0:
            return f"-{cell.wrong_attempts_before_ac}"
        return "-"
    if cell.pending_attempts > 0 and cell.score == 0.0:
        return f"?{cell.pending_attempts}"
    return f"{cell.score:.2f}"


def export_leaderboard_csv(board: LeaderboardDTO) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    header = [
        "rank",
        "user_id",
        "username",
        "participant_name",
        "total_accepted",
        "total_penalty",
        "total_score",
        *[sanitize_csv_cell(p.alias) for p in board.problems],
    ]
    writer.writerow(header)
    for row in board.rows:
        writer.writerow(
            [
                row.rank,
                row.user_id,
                sanitize_csv_cell(row.username),
                sanitize_csv_cell(row.participant_name),
                row.total_accepted,
                row.total_penalty,
                f"{row.total_score:.2f}",
                *[
                    sanitize_csv_cell(_format_problem_cell(board.style, c))
                    for c in row.problem_cells
                ],
            ]
        )
    return buf.getvalue()


def export_leaderboard_json(board: LeaderboardDTO) -> str:
    return json.dumps(board.to_cache_dict(), indent=2)
