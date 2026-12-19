from __future__ import annotations

import logging
from collections.abc import Callable

from django.db import transaction

from reejudge.core.enums import (
    BundleVerificationStatus,
    GradeSyncStatus,
    GradingStatus,
    JobKind,
    TriggerKind,
)
from reejudge.core.helpers.time_helper import utc_now, utc_now_ms
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.modules.bundles.repositories.testcase_bundle_repository import (
    TestcaseBundleRepository,
)
from reejudge.modules.grading.dtos.grading_result_dto import (
    GradeSyncPlanDTO,
    GradingResultMessageDTO,
    GradingRunRecordDTO,
    Phase1SubmitOutcomeDTO,
    ProcessResultDTO,
    ScoreAggregationInputDTO,
)
from reejudge.modules.grading.helpers.score_aggregation_helper import (
    SCORE_EPSILON,
    compute_effective_score,
    should_trigger_grade_sync,
)
from reejudge.modules.grading.interfaces.grade_publisher_interface import (
    ContestLookupPort,
    GradePublisherPort,
)
from reejudge.modules.grading.repositories.grading_run_repository import GradingRunRepository
from reejudge.modules.grading.repositories.grading_telemetry_repository import (
    GradingTelemetryRepository,
)
from reejudge.modules.grading.repositories.user_problem_score_repository import (
    UserProblemScoreRepository,
)
from reejudge.modules.grading.services.grade_sync_service import GradeSyncService
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)
from reejudge.modules.submissions.repositories.custom_run_repository import CustomRunRepository

logger = logging.getLogger(__name__)

_TERMINAL_RUN_STATUSES: frozenset[str] = frozenset(
    {
        GradingStatus.GRADED.value,
        GradingStatus.SYSTEM_ERROR.value,
        GradingStatus.DEAD_LETTER.value,
    }
)
_DONE_SYNC_STATUSES: frozenset[str] = frozenset(
    {
        GradeSyncStatus.SYNCED.value,
        GradeSyncStatus.NA.value,
    }
)


class GradingResultProcessor:
    def __init__(
        self,
        *,
        broker: JobBrokerPort,
        grade_publisher: GradePublisherPort,
        grading_run_repo: GradingRunRepository | None = None,
        telemetry_repo: GradingTelemetryRepository | None = None,
        user_score_repo: UserProblemScoreRepository | None = None,
        problem_repo: ProblemConfigRepository | None = None,
        custom_run_repo: CustomRunRepository | None = None,
        bundle_repo: TestcaseBundleRepository | None = None,
        grade_sync_service: GradeSyncService | None = None,
        contest_lookup: ContestLookupPort | None = None,
    ) -> None:
        self._broker = broker
        self._grading_run_repo = grading_run_repo or GradingRunRepository()
        self._telemetry_repo = telemetry_repo or GradingTelemetryRepository()
        self._user_score_repo = user_score_repo or UserProblemScoreRepository()
        self._problem_repo = problem_repo or ProblemConfigRepository()
        self._custom_run_repo = custom_run_repo or CustomRunRepository()
        self._bundle_repo = bundle_repo or TestcaseBundleRepository()
        self._contest_lookup = contest_lookup
        self._grade_sync_service = grade_sync_service or GradeSyncService(
            grade_publisher=grade_publisher,
            grading_run_repo=self._grading_run_repo,
            user_score_repo=self._user_score_repo,
            problem_repo=self._problem_repo,
        )
        self._handlers: dict[str, Callable[[GradingResultMessageDTO], ProcessResultDTO]] = {
            JobKind.SUBMIT.value: self._process_submit,
            JobKind.CUSTOM_RUN.value: self._process_custom_run,
            JobKind.VERIFY_CHECKER.value: self._process_verify_checker,
        }

    def process_message(self, message: GradingResultMessageDTO) -> ProcessResultDTO:
        handler = self._handlers.get(message.job_kind)
        if handler is None:
            logger.warning(
                "Ignoring unknown job_kind=%s job_id=%s", message.job_kind, message.job_id
            )
            return ProcessResultDTO(
                should_ack=True,
                job_kind=message.job_kind,
                job_id=message.job_id,
            )
        return handler(message)

    def _process_submit(self, message: GradingResultMessageDTO) -> ProcessResultDTO:
        if message.grading_run_id is None:
            logger.warning("SUBMIT result missing grading_run_id job_id=%s", message.job_id)
            return ProcessResultDTO(
                should_ack=True,
                job_kind=message.job_kind,
                job_id=message.job_id,
            )

        phase1 = self._run_phase1_submit(message, message.grading_run_id)
        if phase1.should_cleanup_redis:
            self._cleanup_redis_state(
                job_id=message.job_id,
                user_id=phase1.user_id if phase1.should_release_pending else None,
                problem_id=phase1.problem_id,
            )

        if phase1.sync_plan is None:
            return ProcessResultDTO(
                should_ack=phase1.should_ack,
                job_kind=message.job_kind,
                job_id=message.job_id,
                was_duplicate=phase1.was_duplicate,
                grade_synced=False,
            )

        synced = self._grade_sync_service.sync_grade(phase1.sync_plan)
        return ProcessResultDTO(
            should_ack=synced,
            job_kind=message.job_kind,
            job_id=message.job_id,
            was_duplicate=False,
            grade_synced=synced,
        )

    def _run_phase1_submit(
        self,
        message: GradingResultMessageDTO,
        grading_run_id: int,
    ) -> Phase1SubmitOutcomeDTO:
        with transaction.atomic():
            run = self._grading_run_repo.lock_by_id(grading_run_id)
            if run is None:
                logger.warning(
                    "GradingRun not found id=%s job_id=%s", grading_run_id, message.job_id
                )
                return Phase1SubmitOutcomeDTO(should_ack=True, was_duplicate=False, sync_plan=None)

            if run.status in _TERMINAL_RUN_STATUSES:
                return self._handle_already_terminal_run(run)

            should_release_pending = run.trigger_kind != TriggerKind.REJUDGE.value
            if run.is_late or run.is_staff_submission:
                self._persist_run_and_telemetry(
                    run.id,
                    message,
                    grade_sync_status=GradeSyncStatus.NA.value,
                )
                return Phase1SubmitOutcomeDTO(
                    should_ack=True,
                    was_duplicate=False,
                    sync_plan=None,
                    user_id=run.user_id,
                    problem_id=run.problem_id,
                    should_release_pending=should_release_pending,
                    should_cleanup_redis=True,
                )

            sync_plan = self._persist_and_aggregate_official(run, message)
            return Phase1SubmitOutcomeDTO(
                should_ack=True,
                was_duplicate=False,
                sync_plan=sync_plan,
                user_id=run.user_id,
                problem_id=run.problem_id,
                should_release_pending=should_release_pending,
                should_cleanup_redis=True,
            )

    def _handle_already_terminal_run(self, run: GradingRunRecordDTO) -> Phase1SubmitOutcomeDTO:
        if run.grade_sync_status in _DONE_SYNC_STATUSES:
            return Phase1SubmitOutcomeDTO(should_ack=True, was_duplicate=True, sync_plan=None)

        # Phase 1 already committed earlier; jump directly to Phase 2 retry.
        sync_plan = self._grade_sync_service.build_sync_plan_for_run(run)
        return Phase1SubmitOutcomeDTO(
            should_ack=True,
            was_duplicate=False,
            sync_plan=sync_plan,
        )

    def _persist_and_aggregate_official(
        self,
        run: GradingRunRecordDTO,
        message: GradingResultMessageDTO,
    ) -> GradeSyncPlanDTO | None:
        problem = self._problem_repo.get_by_id(run.problem_id)
        if problem is None:
            self._persist_run_and_telemetry(
                run.id,
                message,
                grade_sync_status=GradeSyncStatus.NA.value,
            )
            return None

        locked_score = self._user_score_repo.lock_or_create(
            run.problem_id,
            run.user_id,
            max_score=problem.max_score,
        )
        prev_sync_status = self._resolve_previous_sync_status(locked_score.effective_grading_run_id)

        self._persist_run_and_telemetry(
            run.id,
            message,
            grade_sync_status=GradeSyncStatus.PENDING.value,
        )

        official_runs = tuple(
            self._grading_run_repo.list_official_latest_runs(run.problem_id, run.user_id)
        )
        aggregation = compute_effective_score(
            ScoreAggregationInputDTO(
                grading_policy=problem.grading_policy,
                scoring_style=problem.scoring_style,
                max_score=problem.max_score,
                completion_threshold=problem.completion_threshold,
                official_runs=official_runs,
            )
        )
        self._user_score_repo.apply_aggregation(
            problem_id=run.problem_id,
            user_id=run.user_id,
            aggregation=aggregation,
        )

        newly_completed = (
            aggregation.is_completion_satisfied and not locked_score.completion_emitted
        )
        is_system_failure = message.status in (
            GradingStatus.SYSTEM_ERROR.value,
            GradingStatus.DEAD_LETTER.value,
        )
        if (
            is_system_failure
            and aggregation.effective_grading_run_id is None
            and abs(aggregation.effective_score - locked_score.effective_score) <= SCORE_EPSILON
        ):
            needs_sync = False
        else:
            needs_sync = should_trigger_grade_sync(
                old_score=locked_score.effective_score,
                new_score=aggregation.effective_score,
                prev_sync_status=prev_sync_status,
                newly_completed=newly_completed,
            )

        if not needs_sync:
            final_status = (
                GradeSyncStatus.NA.value if is_system_failure else GradeSyncStatus.SYNCED.value
            )
            self._grading_run_repo.update_grade_sync_status(run.id, final_status)
            return None

        return GradeSyncPlanDTO(
            grading_run_id=run.id,
            submission_id=run.submission_id,
            problem_id=run.problem_id,
            user_id=run.user_id,
            course_id=run.course_id,
            usage_key=run.usage_key,
            effective_score=aggregation.effective_score,
            max_score=aggregation.max_score,
            should_emit_completion=newly_completed,
        )

    def _resolve_previous_sync_status(self, effective_grading_run_id: int | None) -> str | None:
        if effective_grading_run_id is None:
            return None
        prev_run = self._grading_run_repo.get_by_id(effective_grading_run_id)
        return prev_run.grade_sync_status if prev_run is not None else None

    def _persist_run_and_telemetry(
        self,
        run_id: int,
        message: GradingResultMessageDTO,
        *,
        grade_sync_status: str,
    ) -> None:
        now_dt = utc_now()
        self._grading_run_repo.persist_grading_result(
            run_id=run_id,
            status=message.status,
            verdict=message.verdict,
            raw_score=message.raw_score,
            max_time_ms=message.max_time_ms,
            max_memory_kb=message.max_memory_kb,
            details_json=message.details,
            grade_sync_status=grade_sync_status,
            graded_at=now_dt,
        )
        self._telemetry_repo.upsert_for_run(
            grading_run_id=run_id,
            telemetry=message.telemetry,
            persisted_at_ms=utc_now_ms(),
        )

    def _process_custom_run(self, message: GradingResultMessageDTO) -> ProcessResultDTO:
        if message.custom_run_id is None:
            return ProcessResultDTO(
                should_ack=True,
                job_kind=message.job_kind,
                job_id=message.job_id,
            )

        custom = message.custom_run_result
        updated = self._custom_run_repo.persist_result(
            custom_run_id=message.custom_run_id,
            status=message.status,
            verdict=message.verdict,
            time_ms=custom.time_ms if custom is not None else message.max_time_ms,
            memory_kb=custom.memory_kb if custom is not None else message.max_memory_kb,
            compile_output=custom.compile_output if custom is not None else None,
            stdout_text=custom.stdout_text if custom is not None else None,
            stderr_text=custom.stderr_text if custom is not None else None,
        )
        if updated is not None:
            self._cleanup_redis_state(
                job_id=message.job_id,
                user_id=updated.user_id,
                problem_id=None,
            )
        return ProcessResultDTO(
            should_ack=True,
            job_kind=message.job_kind,
            job_id=message.job_id,
        )

    def _process_verify_checker(self, message: GradingResultMessageDTO) -> ProcessResultDTO:
        if message.bundle_id is None:
            return ProcessResultDTO(
                should_ack=True,
                job_kind=message.job_kind,
                job_id=message.job_id,
            )

        checker_res = message.checker_verification_result
        passed = bool(checker_res.passed) if checker_res is not None else False
        log_text = checker_res.log if checker_res is not None else "Checker verification failed."
        target_status = (
            BundleVerificationStatus.READY.value
            if passed
            else BundleVerificationStatus.FAILED.value
        )

        with transaction.atomic():
            bundle = self._bundle_repo.update_verification_status(
                message.bundle_id,
                status=target_status,
                verification_log=log_text,
            )
            if bundle is not None and passed:
                self._problem_repo.set_active_bundle(bundle.problem_id, bundle.id)

        return ProcessResultDTO(
            should_ack=True,
            job_kind=message.job_kind,
            job_id=message.job_id,
        )

    def _cleanup_redis_state(
        self,
        *,
        job_id: str,
        user_id: int | None,
        problem_id: int | None,
    ) -> None:
        if user_id is not None:
            try:
                self._broker.release_pending_slot(user_id=user_id, job_id=job_id)
            except Exception:
                logger.warning(
                    "Failed releasing pending slot job_id=%s user_id=%s", job_id, user_id
                )

        try:
            self._broker.clear_running_status(job_id)
        except Exception:
            logger.warning("Failed clearing status cache job_id=%s", job_id)

        if problem_id is not None and self._contest_lookup is not None:
            for contest_id in self._contest_lookup.list_contest_ids_for_problem(problem_id):
                try:
                    self._broker.invalidate_scoreboard(contest_id)
                except Exception:
                    logger.warning("Failed invalidating scoreboard contest_id=%s", contest_id)
