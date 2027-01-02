from __future__ import annotations

import logging

from reejudge.core.enums import GradeSyncStatus
from reejudge.modules.grading.dtos.grading_result_dto import (
    GradePublishPayloadDTO,
    GradeSyncPlanDTO,
    GradingRunRecordDTO,
)
from reejudge.modules.grading.helpers.score_aggregation_helper import should_emit_completion
from reejudge.modules.grading.interfaces.grade_publisher_interface import (
    GradePublisherPort,
    GradeSyncTargetNotFoundError,
)
from reejudge.modules.grading.repositories.grading_run_repository import GradingRunRepository
from reejudge.modules.grading.repositories.user_problem_score_repository import (
    UserProblemScoreRepository,
)
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)

logger = logging.getLogger(__name__)


class GradeSyncService:
    def __init__(
        self,
        *,
        grade_publisher: GradePublisherPort | None = None,
        grading_run_repo: GradingRunRepository | None = None,
        user_score_repo: UserProblemScoreRepository | None = None,
        problem_repo: ProblemConfigRepository | None = None,
    ) -> None:
        self._grade_publisher = grade_publisher
        self._grading_run_repo = grading_run_repo or GradingRunRepository()
        self._user_score_repo = user_score_repo or UserProblemScoreRepository()
        self._problem_repo = problem_repo or ProblemConfigRepository()

    def build_sync_plan_for_run(self, run: GradingRunRecordDTO) -> GradeSyncPlanDTO | None:
        score = self._user_score_repo.get_for_problem_and_user(run.problem_id, run.user_id)
        problem = self._problem_repo.get_by_id(run.problem_id)
        if score is None or problem is None:
            return None

        effective_verdict = run.verdict
        if score.effective_grading_run_id is not None and score.effective_grading_run_id != run.id:
            eff_run = self._grading_run_repo.get_by_id(score.effective_grading_run_id)
            effective_verdict = eff_run.verdict if eff_run is not None else None

        is_completed = should_emit_completion(
            scoring_style=problem.scoring_style,
            verdict=effective_verdict,
            effective_score=score.effective_score,
            max_score=score.max_score,
            completion_threshold=problem.completion_threshold,
        )
        return GradeSyncPlanDTO(
            grading_run_id=run.id,
            submission_id=run.submission_id,
            problem_id=run.problem_id,
            user_id=run.user_id,
            course_id=run.course_id,
            usage_key=run.usage_key,
            effective_score=score.effective_score,
            max_score=score.max_score,
            should_emit_completion=is_completed and not score.completion_emitted,
        )

    def sync_grade(self, plan: GradeSyncPlanDTO) -> bool:
        if self._grade_publisher is None:
            self._grading_run_repo.update_grade_sync_status(
                plan.grading_run_id,
                GradeSyncStatus.NA.value,
            )
            return True
        # Called strictly outside any oj_* DB transaction so LMS signals never hold row locks.
        payload = GradePublishPayloadDTO(
            user_id=plan.user_id,
            course_id=plan.course_id,
            usage_key=plan.usage_key,
            raw_earned=plan.effective_score,
            raw_possible=plan.max_score,
            only_if_higher=False,
            event_transaction_id=f"reejudge:{plan.grading_run_id}:{plan.effective_score:.6f}",
        )
        try:
            self._grade_publisher.publish_score(payload)
            if plan.should_emit_completion:
                self._grade_publisher.emit_completion(
                    plan.user_id,
                    plan.course_id,
                    plan.usage_key,
                )
                self._user_score_repo.mark_completion_emitted(plan.problem_id, plan.user_id)
            self._grading_run_repo.update_grade_sync_status(
                plan.grading_run_id,
                GradeSyncStatus.SYNCED.value,
            )
            return True
        except GradeSyncTargetNotFoundError:
            logger.warning(
                "Phase 2 grade sync skipped: host target permanently missing; marking NA.",
                extra={
                    "submission_id": plan.submission_id,
                    "grading_run_id": plan.grading_run_id,
                    "usage_key": plan.usage_key,
                },
            )
            self._grading_run_repo.update_grade_sync_status(
                plan.grading_run_id,
                GradeSyncStatus.NA.value,
            )
            return True
        except Exception:
            logger.exception(
                "Phase 2 grade sync failed; leaving message unacked for retry.",
                extra={
                    "submission_id": plan.submission_id,
                    "grading_run_id": plan.grading_run_id,
                },
            )
            self._grading_run_repo.update_grade_sync_status(
                plan.grading_run_id,
                GradeSyncStatus.FAILED.value,
            )
            return False
