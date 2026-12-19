from __future__ import annotations

import logging
import uuid
from dataclasses import replace

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.enums import GradingStatus
from reejudge.core.errors.exceptions import (
    BrokerUnavailableError,
    NoActiveTestcaseBundleError,
    ResourceNotFoundError,
)
from reejudge.core.helpers.time_helper import utc_now_ms
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.modules.bundles.interfaces import TestcaseBundleRepositoryPort
from reejudge.modules.bundles.repositories import TestcaseBundleRepository
from reejudge.modules.problems.interfaces import ProblemConfigRepositoryPort
from reejudge.modules.problems.repositories import ProblemConfigRepository
from reejudge.modules.submissions.dtos import BulkRejudgeResultDTO, RejudgeResultDTO
from reejudge.modules.submissions.helpers import (
    build_submit_job_message,
    determine_submit_priority,
)
from reejudge.modules.submissions.interfaces import SubmissionRepositoryPort
from reejudge.modules.submissions.repositories import SubmissionRepository

logger = logging.getLogger(__name__)


class RejudgeService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        bundle_repo: TestcaseBundleRepositoryPort | None = None,
        submission_repo: SubmissionRepositoryPort | None = None,
        broker: JobBrokerPort | None = None,
    ) -> None:
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._bundle_repo: TestcaseBundleRepositoryPort = (
            bundle_repo if bundle_repo is not None else TestcaseBundleRepository()
        )
        self._submission_repo: SubmissionRepositoryPort = (
            submission_repo if submission_repo is not None else SubmissionRepository()
        )
        self._broker: JobBrokerPort = broker if broker is not None else RedisStreamsBrokerClient()

    def rejudge_submission(self, submission_id: int) -> RejudgeResultDTO:
        record = self._submission_repo.get_submission_with_latest_run(
            submission_id,
            include_source=True,
        )
        if record is None or record.source_code is None:
            raise ResourceNotFoundError(
                "Submission not found.",
                details={"submission_id": submission_id},
            )

        problem = self._problem_repo.get_by_id(record.problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": record.problem_id},
            )
        if problem.active_bundle_id is None:
            raise NoActiveTestcaseBundleError(
                "Problem does not have an active published test case bundle.",
                details={"problem_id": problem.id},
            )
        bundle = self._bundle_repo.get_by_id(problem.active_bundle_id)
        if bundle is None:
            raise NoActiveTestcaseBundleError(
                "Active test case bundle record could not be found.",
                details={"problem_id": problem.id},
            )

        job_id = str(uuid.uuid4())
        priority = determine_submit_priority(problem_mode=problem.mode, is_rejudge=True)
        result = self._submission_repo.create_rejudge_run(
            submission_id=record.submission_id,
            bundle_id=bundle.id,
            job_id=job_id,
            priority=priority.value,
        )

        payload = build_submit_job_message(
            job_id=job_id,
            submission_id=record.submission_id,
            grading_run_id=result.grading_run_id,
            problem=problem,
            bundle_sha256=bundle.sha256,
            checker_language=bundle.checker_language,
            language=record.language,
            source_code=record.source_code,
            enqueued_at_ms=utc_now_ms(),
        )
        try:
            msg_id = self._broker.enqueue_job(priority, payload)
            updated = self._submission_repo.mark_run_queued_if_pending(
                result.grading_run_id,
                msg_id,
            )
            if updated > 0:
                return replace(result, status=GradingStatus.QUEUED.value)
        except BrokerUnavailableError:
            logger.warning(
                "Broker enqueue failed during rejudge; leaving PENDING_ENQUEUE",
                extra={
                    "submission_id": record.submission_id,
                    "grading_run_id": result.grading_run_id,
                },
            )
        return result

    def rejudge_problem(self, problem_id: int) -> BulkRejudgeResultDTO:
        problem = self._problem_repo.get_by_id(problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        if problem.active_bundle_id is None:
            raise NoActiveTestcaseBundleError(
                "Problem does not have an active published test case bundle.",
                details={"problem_id": problem_id},
            )

        submission_ids = self._submission_repo.list_ids_for_problem(problem_id)
        run_ids = tuple(self.rejudge_submission(sub_id).grading_run_id for sub_id in submission_ids)
        return BulkRejudgeResultDTO(
            problem_id=problem_id,
            total_rejudged=len(run_ids),
            grading_run_ids=run_ids,
        )

    def resolve_course_id_for_submission(self, submission_id: int) -> str:
        record = self._submission_repo.get_submission_with_latest_run(submission_id)
        return record.course_id if record is not None else ""

    def resolve_course_id_for_problem(self, problem_id: int) -> str:
        problem = self._problem_repo.get_by_id(problem_id)
        return problem.course_id if problem is not None else ""
