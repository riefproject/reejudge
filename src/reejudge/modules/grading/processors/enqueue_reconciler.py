from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from reejudge.core.constants import (
    DEFAULT_ENQUEUE_MAX_AGE_SECONDS,
    DEFAULT_ENQUEUE_MAX_RETRIES,
    DEFAULT_ENQUEUE_STALE_SECONDS,
)
from reejudge.core.enums import JobPriority, TriggerKind
from reejudge.core.helpers.time_helper import utc_now, utc_now_ms
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.modules.bundles.repositories.testcase_bundle_repository import (
    TestcaseBundleRepository,
)
from reejudge.modules.grading.dtos.grading_result_dto import (
    GradingRunRecordDTO,
    ReconcileStatsDTO,
)
from reejudge.modules.grading.repositories.grading_run_repository import GradingRunRepository
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)
from reejudge.modules.submissions.dtos.submission_dto import PendingCustomRunRecordDTO
from reejudge.modules.submissions.helpers.job_message_helper import (
    build_custom_run_job_message,
    build_submit_job_message,
)
from reejudge.modules.submissions.repositories.custom_run_repository import CustomRunRepository
from reejudge.modules.submissions.repositories.submission_repository import SubmissionRepository

logger = logging.getLogger(__name__)


class EnqueueReconciler:
    def __init__(
        self,
        *,
        broker: JobBrokerPort,
        grading_run_repo: GradingRunRepository | None = None,
        submission_repo: SubmissionRepository | None = None,
        custom_run_repo: CustomRunRepository | None = None,
        problem_repo: ProblemConfigRepository | None = None,
        bundle_repo: TestcaseBundleRepository | None = None,
        stale_seconds: int = DEFAULT_ENQUEUE_STALE_SECONDS,
        max_age_seconds: int = DEFAULT_ENQUEUE_MAX_AGE_SECONDS,
        max_retries: int = DEFAULT_ENQUEUE_MAX_RETRIES,
    ) -> None:
        self._broker = broker
        self._grading_run_repo = grading_run_repo or GradingRunRepository()
        self._submission_repo = submission_repo or SubmissionRepository()
        self._custom_run_repo = custom_run_repo or CustomRunRepository()
        self._problem_repo = problem_repo or ProblemConfigRepository()
        self._bundle_repo = bundle_repo or TestcaseBundleRepository()
        self._stale_seconds = stale_seconds
        self._max_age_seconds = max_age_seconds
        self._max_retries = max_retries
        self._retry_counts: dict[str, int] = {}

    def run_once(self, *, now: datetime | None = None) -> ReconcileStatsDTO:
        current = now or utc_now()
        cutoff = current - timedelta(seconds=self._stale_seconds)
        requeued = 0
        failed = 0

        for run in self._grading_run_repo.find_stale_pending_enqueue(cutoff):
            ok_delta, fail_delta = self._reconcile_grading_run(run, current)
            requeued += ok_delta
            failed += fail_delta

        for custom_run in self._custom_run_repo.find_stale_pending_enqueue(cutoff):
            ok_delta, fail_delta = self._reconcile_custom_run(custom_run, current)
            requeued += ok_delta
            failed += fail_delta

        return ReconcileStatsDTO(requeued_count=requeued, failed_count=failed)

    def _is_expired(self, job_id: str, created_at: datetime, now: datetime) -> bool:
        age_sec = (now - created_at).total_seconds()
        return (
            age_sec > self._max_age_seconds
            or self._retry_counts.get(job_id, 0) >= self._max_retries
        )

    def _attempt_enqueue_with_retry(
        self,
        *,
        job_id: str,
        priority: JobPriority,
        payload: dict[str, Any],
        on_success: Callable[[str], None],
        on_exhausted: Callable[[], None],
    ) -> tuple[int, int]:
        try:
            msg_id = self._broker.enqueue_job(priority, payload)
        except Exception:
            attempts = self._retry_counts.get(job_id, 0) + 1
            self._retry_counts[job_id] = attempts
            logger.warning(
                "Enqueue retry %d/%d failed for job_id=%s", attempts, self._max_retries, job_id
            )
            if attempts >= self._max_retries:
                on_exhausted()
                return (0, 1)
            return (0, 0)

        on_success(msg_id)
        self._retry_counts.pop(job_id, None)
        return (1, 0)

    def _reconcile_grading_run(self, run: GradingRunRecordDTO, now: datetime) -> tuple[int, int]:
        if self._is_expired(run.job_id, run.created_at, now):
            self._fail_grading_run(run)
            return (0, 1)

        problem = self._problem_repo.get_by_id(run.problem_id)
        bundle = self._bundle_repo.get_by_id(run.bundle_id)
        submission = self._submission_repo.get_submission_with_latest_run(
            run.submission_id,
            include_source=True,
        )
        if (
            problem is None
            or bundle is None
            or submission is None
            or submission.source_code is None
        ):
            self._fail_grading_run(run)
            return (0, 1)

        payload = build_submit_job_message(
            job_id=run.job_id,
            submission_id=run.submission_id,
            grading_run_id=run.id,
            problem=problem,
            bundle_sha256=bundle.sha256,
            checker_language=bundle.checker_language,
            language=submission.language,
            source_code=submission.source_code,
            enqueued_at_ms=utc_now_ms(),
        )
        return self._attempt_enqueue_with_retry(
            job_id=run.job_id,
            priority=JobPriority(run.priority),
            payload=payload,
            on_success=lambda msg_id: self._grading_run_repo.mark_queued_if_pending(run.id, msg_id),
            on_exhausted=lambda: self._fail_grading_run(run),
        )

    def _reconcile_custom_run(
        self,
        custom_run: PendingCustomRunRecordDTO,
        now: datetime,
    ) -> tuple[int, int]:
        if self._is_expired(custom_run.job_id, custom_run.created_at, now):
            self._fail_custom_run(custom_run)
            return (0, 1)

        problem = self._problem_repo.get_by_id(custom_run.problem_id)
        if problem is None:
            self._fail_custom_run(custom_run)
            return (0, 1)

        payload = build_custom_run_job_message(
            job_id=custom_run.job_id,
            custom_run_id=custom_run.custom_run_id,
            problem=problem,
            language=custom_run.language,
            source_code=custom_run.source_code,
            custom_input=custom_run.custom_input,
            enqueued_at_ms=utc_now_ms(),
        )
        return self._attempt_enqueue_with_retry(
            job_id=custom_run.job_id,
            priority=JobPriority.HIGH,
            payload=payload,
            on_success=lambda msg_id: self._custom_run_repo.mark_queued_if_pending(
                custom_run.custom_run_id,
                msg_id,
            ),
            on_exhausted=lambda: self._fail_custom_run(custom_run),
        )

    def _fail_grading_run(self, run: GradingRunRecordDTO) -> None:
        self._grading_run_repo.mark_system_error_if_pending(run.id)
        self._retry_counts.pop(run.job_id, None)
        if run.trigger_kind != TriggerKind.REJUDGE.value:
            self._safe_release_pending(run.user_id, run.job_id)

    def _fail_custom_run(self, custom_run: PendingCustomRunRecordDTO) -> None:
        self._custom_run_repo.mark_system_error_if_pending(custom_run.custom_run_id)
        self._retry_counts.pop(custom_run.job_id, None)
        self._safe_release_pending(custom_run.user_id, custom_run.job_id)

    def _safe_release_pending(self, user_id: int, job_id: str) -> None:
        try:
            self._broker.release_pending_slot(user_id=user_id, job_id=job_id)
        except Exception:
            logger.warning(
                "Failed releasing pending slot after enqueue exhaustion job_id=%s user_id=%s",
                job_id,
                user_id,
            )
