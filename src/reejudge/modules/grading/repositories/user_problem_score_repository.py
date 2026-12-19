from __future__ import annotations

from contextlib import suppress

from django.db import IntegrityError, transaction

from reejudge.modules.grading.dtos.grading_result_dto import (
    ScoreAggregationOutputDTO,
    UserProblemScoreRecordDTO,
)
from reejudge.modules.grading.models.user_problem_score_model import UserProblemScore


def _to_score_dto(row: UserProblemScore) -> UserProblemScoreRecordDTO:
    return UserProblemScoreRecordDTO(
        id=row.id,
        problem_id=row.problem_id,
        user_id=row.user_id,
        effective_submission_id=row.effective_submission_id,
        effective_grading_run_id=row.effective_grading_run_id,
        effective_score=row.effective_score,
        max_score=row.max_score,
        official_attempt_count=row.official_attempt_count,
        icpc_wrong_before_ac=row.icpc_wrong_before_ac,
        first_ac_at=row.first_ac_at,
        last_affecting_at=row.last_affecting_at,
        completion_emitted=row.completion_emitted,
    )


class UserProblemScoreRepository:
    def lock_or_create(
        self,
        problem_id: int,
        user_id: int,
        *,
        max_score: float = 100.0,
    ) -> UserProblemScoreRecordDTO:
        with suppress(IntegrityError), transaction.atomic():
            UserProblemScore.objects.get_or_create(
                problem_id=problem_id,
                user_id=user_id,
                defaults={"max_score": max_score},
            )
        row = UserProblemScore.objects.lock_for_problem_and_user(problem_id, user_id).get()
        return _to_score_dto(row)

    def get_for_problem_and_user(
        self,
        problem_id: int,
        user_id: int,
    ) -> UserProblemScoreRecordDTO | None:
        row = UserProblemScore.objects.for_problem_and_user(problem_id, user_id).first()
        return _to_score_dto(row) if row is not None else None

    def apply_aggregation(
        self,
        *,
        problem_id: int,
        user_id: int,
        aggregation: ScoreAggregationOutputDTO,
    ) -> UserProblemScoreRecordDTO:
        row = UserProblemScore.objects.lock_for_problem_and_user(problem_id, user_id).get()
        row.effective_submission_id = aggregation.effective_submission_id
        row.effective_grading_run_id = aggregation.effective_grading_run_id
        row.effective_score = aggregation.effective_score
        row.max_score = aggregation.max_score
        row.official_attempt_count = aggregation.official_attempt_count
        row.icpc_wrong_before_ac = aggregation.icpc_wrong_before_ac
        row.first_ac_at = aggregation.first_ac_at
        row.last_affecting_at = aggregation.last_affecting_at
        row.save(
            update_fields=[
                "effective_submission",
                "effective_grading_run",
                "effective_score",
                "max_score",
                "official_attempt_count",
                "icpc_wrong_before_ac",
                "first_ac_at",
                "last_affecting_at",
                "updated_at",
            ]
        )
        return _to_score_dto(row)

    def mark_completion_emitted(self, problem_id: int, user_id: int) -> int:
        return int(
            UserProblemScore.objects.for_problem_and_user(problem_id, user_id).update(
                completion_emitted=True
            )
        )
