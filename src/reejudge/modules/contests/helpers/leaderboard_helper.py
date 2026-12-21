from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from reejudge.core.enums import GradingStatus, ScoreboardView, ScoringStyle, Verdict
from reejudge.modules.contests.dtos.contest_dto import (
    ContestDTO,
    ContestProblemItemDTO,
    ContestSubmissionRowDTO,
    LeaderboardDTO,
    LeaderboardProblemCellDTO,
    LeaderboardRowDTO,
)
from reejudge.modules.grading.helpers.score_aggregation_helper import (
    EXCLUDED_ATTEMPT_VERDICTS,
    NON_PENALTY_ICPC_VERDICTS,
    SCORE_EPSILON,
)

_MAX_DATETIME = datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)


def resolve_scoreboard_view(
    *,
    freeze_time: datetime | None,
    now: datetime,
    is_staff: bool,
) -> ScoreboardView:
    if is_staff:
        return ScoreboardView.OFFICIAL
    if freeze_time is not None and now >= freeze_time:
        return ScoreboardView.FROZEN
    return ScoreboardView.OFFICIAL


def compute_leaderboard(
    *,
    contest: ContestDTO,
    submissions: list[ContestSubmissionRowDTO],
    view: ScoreboardView,
    now: datetime,
) -> LeaderboardDTO:
    eligible = _filter_eligible_submissions(contest, submissions, view)
    by_user_problem: dict[int, dict[int, list[ContestSubmissionRowDTO]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in eligible:
        by_user_problem[row.user_id][row.problem_id].append(row)

    unsorted_rows: list[LeaderboardRowDTO] = []
    for user_id, prob_map in by_user_problem.items():
        unsorted_rows.append(_build_user_row(contest, user_id, prob_map))

    ranked = _sort_and_rank_rows(unsorted_rows, contest.style)
    return LeaderboardDTO(
        contest_id=contest.id,
        course_id=contest.course_id,
        title=contest.title,
        style=contest.style,
        view=view.value,
        is_frozen=view == ScoreboardView.FROZEN,
        generated_at=now,
        problems=contest.problems,
        rows=tuple(ranked),
    )


def leaderboard_from_cache_dict(raw: dict[str, Any]) -> LeaderboardDTO:
    problems = tuple(
        ContestProblemItemDTO(
            problem_id=int(p["problem_id"]),
            alias=str(p["alias"]),
            sort_order=int(p["sort_order"]),
            max_score=float(p["max_score"]),
        )
        for p in raw["problems"]
    )
    rows = tuple(
        LeaderboardRowDTO(
            rank=int(r["rank"]),
            user_id=int(r["user_id"]),
            total_accepted=int(r["total_accepted"]),
            total_penalty=int(r["total_penalty"]),
            total_score=float(r["total_score"]),
            last_accepted_at=_parse_iso(r.get("last_accepted_at")),
            last_affecting_at=_parse_iso(r.get("last_affecting_at")),
            is_virtual=bool(r.get("is_virtual", False)),
            problem_cells=tuple(
                LeaderboardProblemCellDTO(
                    problem_id=int(c["problem_id"]),
                    alias=str(c["alias"]),
                    verdict=str(c["verdict"]) if c.get("verdict") is not None else None,
                    score=float(c["score"]),
                    is_accepted=bool(c["is_accepted"]),
                    wrong_attempts_before_ac=int(c["wrong_attempts_before_ac"]),
                    accepted_penalty_minutes=(
                        int(c["accepted_penalty_minutes"])
                        if c.get("accepted_penalty_minutes") is not None
                        else None
                    ),
                )
                for c in r["problem_cells"]
            ),
        )
        for r in raw["rows"]
    )
    return LeaderboardDTO(
        contest_id=int(raw["contest_id"]),
        course_id=str(raw["course_id"]),
        title=str(raw["title"]),
        style=str(raw["style"]),
        view=str(raw["view"]),
        is_frozen=bool(raw["is_frozen"]),
        generated_at=datetime.fromisoformat(str(raw["generated_at"])),
        problems=problems,
        rows=rows,
    )


def _filter_eligible_submissions(
    contest: ContestDTO,
    submissions: list[ContestSubmissionRowDTO],
    view: ScoreboardView,
) -> list[ContestSubmissionRowDTO]:
    registered_ids = {p.problem_id for p in contest.problems}
    freeze_cutoff = contest.freeze_time if view == ScoreboardView.FROZEN else None

    filtered: list[ContestSubmissionRowDTO] = []
    for sub in submissions:
        if sub.problem_id not in registered_ids:
            continue
        if sub.submitted_at < contest.start_time or sub.submitted_at > contest.end_time:
            continue
        if freeze_cutoff is not None and sub.submitted_at >= freeze_cutoff:
            continue
        if sub.status != GradingStatus.GRADED.value or sub.verdict is None:
            continue
        if sub.verdict in EXCLUDED_ATTEMPT_VERDICTS:
            continue
        filtered.append(sub)

    filtered.sort(key=lambda s: (s.submitted_at, s.submission_id))
    return filtered


def _build_user_row(
    contest: ContestDTO,
    user_id: int,
    prob_map: dict[int, list[ContestSubmissionRowDTO]],
) -> LeaderboardRowDTO:
    cells: list[LeaderboardProblemCellDTO] = []
    total_accepted = 0
    total_penalty = 0
    total_score = 0.0
    last_accepted_at: datetime | None = None
    last_affecting_at: datetime | None = None

    for prob in contest.problems:
        subs = prob_map.get(prob.problem_id, [])
        if contest.style == ScoringStyle.ICPC.value:
            cell, ac_time = _build_icpc_cell(contest, prob, subs)
            if cell.is_accepted:
                total_accepted += 1
                total_penalty += cell.accepted_penalty_minutes or 0
                if ac_time is not None and (last_accepted_at is None or ac_time > last_accepted_at):
                    last_accepted_at = ac_time
            total_score += cell.score
        else:
            cell, affecting_time = _build_ioi_cell(prob, subs)
            if cell.is_accepted:
                total_accepted += 1
            total_score += cell.score
            if (
                affecting_time is not None
                and cell.score > SCORE_EPSILON
                and (last_affecting_at is None or affecting_time > last_affecting_at)
            ):
                last_affecting_at = affecting_time
        cells.append(cell)

    return LeaderboardRowDTO(
        rank=0,
        user_id=user_id,
        total_accepted=total_accepted,
        total_penalty=total_penalty,
        total_score=round(total_score, 6),
        last_accepted_at=last_accepted_at,
        last_affecting_at=last_affecting_at,
        problem_cells=tuple(cells),
    )


def _build_icpc_cell(
    contest: ContestDTO,
    prob: ContestProblemItemDTO,
    subs: list[ContestSubmissionRowDTO],
) -> tuple[LeaderboardProblemCellDTO, datetime | None]:
    if not subs:
        return (
            LeaderboardProblemCellDTO(
                problem_id=prob.problem_id,
                alias=prob.alias,
                verdict=None,
                score=0.0,
                is_accepted=False,
                wrong_attempts_before_ac=0,
                accepted_penalty_minutes=None,
            ),
            None,
        )

    wrong_before_ac = 0
    for sub in subs:
        if sub.verdict == Verdict.AC.value:
            elapsed_min = max(0, int((sub.submitted_at - contest.start_time).total_seconds() // 60))
            penalty = elapsed_min + wrong_before_ac * contest.wrong_submission_penalty_minutes
            return (
                LeaderboardProblemCellDTO(
                    problem_id=prob.problem_id,
                    alias=prob.alias,
                    verdict=Verdict.AC.value,
                    score=prob.max_score,
                    is_accepted=True,
                    wrong_attempts_before_ac=wrong_before_ac,
                    accepted_penalty_minutes=penalty,
                ),
                sub.submitted_at,
            )
        if sub.verdict not in NON_PENALTY_ICPC_VERDICTS:
            wrong_before_ac += 1

    return (
        LeaderboardProblemCellDTO(
            problem_id=prob.problem_id,
            alias=prob.alias,
            verdict=subs[-1].verdict,
            score=0.0,
            is_accepted=False,
            wrong_attempts_before_ac=wrong_before_ac,
            accepted_penalty_minutes=None,
        ),
        None,
    )


def _build_ioi_cell(
    prob: ContestProblemItemDTO,
    subs: list[ContestSubmissionRowDTO],
) -> tuple[LeaderboardProblemCellDTO, datetime | None]:
    scored = [sub for sub in subs if sub.raw_score is not None]
    if not scored:
        return (
            LeaderboardProblemCellDTO(
                problem_id=prob.problem_id,
                alias=prob.alias,
                verdict=subs[-1].verdict if subs else None,
                score=0.0,
                is_accepted=False,
                wrong_attempts_before_ac=0,
                accepted_penalty_minutes=None,
            ),
            None,
        )

    best = scored[0]
    for candidate in scored[1:]:
        if float(candidate.raw_score or 0.0) > float(best.raw_score or 0.0) + SCORE_EPSILON:
            best = candidate

    best_score = float(best.raw_score or 0.0)
    is_ac = best.verdict == Verdict.AC.value or best_score + SCORE_EPSILON >= prob.max_score
    return (
        LeaderboardProblemCellDTO(
            problem_id=prob.problem_id,
            alias=prob.alias,
            verdict=best.verdict,
            score=best_score,
            is_accepted=is_ac,
            wrong_attempts_before_ac=0,
            accepted_penalty_minutes=None,
        ),
        best.submitted_at,
    )


def _sort_and_rank_rows(rows: list[LeaderboardRowDTO], style: str) -> list[LeaderboardRowDTO]:
    def _tie_key(row: LeaderboardRowDTO) -> tuple[object, ...]:
        if style == ScoringStyle.ICPC.value:
            return (
                -row.total_accepted,
                row.total_penalty,
                row.last_accepted_at or _MAX_DATETIME,
            )
        return (
            -round(row.total_score, 6),
            row.last_affecting_at or _MAX_DATETIME,
        )

    sorted_rows = sorted(rows, key=lambda r: (*_tie_key(r), r.user_id))
    ranked: list[LeaderboardRowDTO] = []
    prev_key: tuple[object, ...] | None = None
    current_rank = 0

    for idx, row in enumerate(sorted_rows, start=1):
        key = _tie_key(row)
        if key != prev_key:
            current_rank = idx
            prev_key = key
        ranked.append(
            LeaderboardRowDTO(
                rank=current_rank,
                user_id=row.user_id,
                total_accepted=row.total_accepted,
                total_penalty=row.total_penalty,
                total_score=row.total_score,
                last_accepted_at=row.last_accepted_at,
                last_affecting_at=row.last_affecting_at,
                problem_cells=row.problem_cells,
            )
        )
    return ranked


def _parse_iso(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    return datetime.fromisoformat(raw)
