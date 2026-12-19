from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import TypeAlias

from reejudge.core.enums import GradeSyncStatus, GradingPolicy, GradingStatus, ScoringStyle, Verdict
from reejudge.modules.grading.dtos.grading_result_dto import (
    OfficialSubmissionRunDTO,
    ScoreAggregationInputDTO,
    ScoreAggregationOutputDTO,
)

SCORE_EPSILON = 1e-9
EXCLUDED_ATTEMPT_VERDICTS: frozenset[str] = frozenset({Verdict.SE.value, "IE"})
NON_PENALTY_ICPC_VERDICTS: frozenset[str] = frozenset(
    {Verdict.AC.value, Verdict.CE.value, Verdict.SE.value, "IE"}
)

PolicySelector: TypeAlias = Callable[[list[OfficialSubmissionRunDTO]], OfficialSubmissionRunDTO]
CompletionRule: TypeAlias = Callable[[str | None, float, float, float], bool]


def compute_effective_score(agg_input: ScoreAggregationInputDTO) -> ScoreAggregationOutputDTO:
    ordered = sorted(
        agg_input.official_runs,
        key=lambda run: (run.submitted_at, run.submission_id),
    )
    graded_valid = [run for run in ordered if _is_counted_official_run(run)]

    official_attempt_count = len(graded_valid)
    first_ac_at, icpc_wrong_before_ac = _compute_icpc_metrics(graded_valid)
    selected = _select_effective_run(graded_valid, agg_input.grading_policy)

    if selected is None:
        return ScoreAggregationOutputDTO(
            effective_submission_id=None,
            effective_grading_run_id=None,
            effective_verdict=None,
            effective_score=0.0,
            max_score=agg_input.max_score,
            official_attempt_count=official_attempt_count,
            icpc_wrong_before_ac=icpc_wrong_before_ac,
            first_ac_at=first_ac_at,
            last_affecting_at=None,
            is_completion_satisfied=False,
        )

    effective_score = float(selected.raw_score or 0.0)
    is_completed = should_emit_completion(
        scoring_style=agg_input.scoring_style,
        verdict=selected.verdict,
        effective_score=effective_score,
        max_score=agg_input.max_score,
        completion_threshold=agg_input.completion_threshold,
    )
    return ScoreAggregationOutputDTO(
        effective_submission_id=selected.submission_id,
        effective_grading_run_id=selected.grading_run_id,
        effective_verdict=selected.verdict,
        effective_score=effective_score,
        max_score=agg_input.max_score,
        official_attempt_count=official_attempt_count,
        icpc_wrong_before_ac=icpc_wrong_before_ac,
        first_ac_at=first_ac_at,
        last_affecting_at=selected.submitted_at,
        is_completion_satisfied=is_completed,
    )


def should_emit_completion(
    scoring_style: str,
    verdict: str | None,
    effective_score: float,
    max_score: float,
    completion_threshold: float,
) -> bool:
    rule = _COMPLETION_RULES.get(scoring_style, _is_ioi_completed)
    return rule(verdict, effective_score, max_score, completion_threshold)


def should_trigger_grade_sync(
    old_score: float,
    new_score: float,
    prev_sync_status: str | None,
    newly_completed: bool,
) -> bool:
    if abs(new_score - old_score) > SCORE_EPSILON:
        return True
    if prev_sync_status != GradeSyncStatus.SYNCED.value:
        return True
    return newly_completed


def _is_counted_official_run(run: OfficialSubmissionRunDTO) -> bool:
    return (
        run.status == GradingStatus.GRADED.value
        and run.verdict is not None
        and run.verdict not in EXCLUDED_ATTEMPT_VERDICTS
    )


def _compute_icpc_metrics(
    chronological_valid_runs: list[OfficialSubmissionRunDTO],
) -> tuple[datetime | None, int]:
    wrong_before_ac = 0
    for run in chronological_valid_runs:
        if run.verdict == Verdict.AC.value:
            return run.submitted_at, wrong_before_ac
        if run.verdict not in NON_PENALTY_ICPC_VERDICTS:
            wrong_before_ac += 1
    return None, wrong_before_ac


def _select_effective_run(
    chronological_valid_runs: list[OfficialSubmissionRunDTO],
    grading_policy: str,
) -> OfficialSubmissionRunDTO | None:
    scored = [run for run in chronological_valid_runs if run.raw_score is not None]
    if not scored:
        return None
    selector = _POLICY_SELECTORS.get(grading_policy, _select_best_score)
    return selector(scored)


def _select_best_score(scored_runs: list[OfficialSubmissionRunDTO]) -> OfficialSubmissionRunDTO:
    best = scored_runs[0]
    for candidate in scored_runs[1:]:
        if float(candidate.raw_score or 0.0) > float(best.raw_score or 0.0) + SCORE_EPSILON:
            best = candidate
    return best


def _select_last_submission(
    scored_runs: list[OfficialSubmissionRunDTO],
) -> OfficialSubmissionRunDTO:
    return scored_runs[-1]


def _is_icpc_completed(
    verdict: str | None,
    effective_score: float,
    max_score: float,
    completion_threshold: float,
) -> bool:
    del effective_score, max_score, completion_threshold
    return verdict == Verdict.AC.value


def _is_ioi_completed(
    verdict: str | None,
    effective_score: float,
    max_score: float,
    completion_threshold: float,
) -> bool:
    del verdict
    if max_score <= 0.0:
        return False
    return (effective_score / max_score) + SCORE_EPSILON >= completion_threshold


_POLICY_SELECTORS: dict[str, PolicySelector] = {
    GradingPolicy.BEST_SCORE.value: _select_best_score,
    GradingPolicy.LAST_SUBMISSION.value: _select_last_submission,
}

_COMPLETION_RULES: dict[str, CompletionRule] = {
    ScoringStyle.ICPC.value: _is_icpc_completed,
    ScoringStyle.IOI.value: _is_ioi_completed,
}
