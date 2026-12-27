from __future__ import annotations

from dataclasses import replace

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.contest_registry import get_contest_context_resolver
from reejudge.core.enums import GradingStatus
from reejudge.core.errors.exceptions import PermissionDeniedError, ResourceNotFoundError
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.modules.problems.helpers import (
    mask_verdict_payload,
    resolve_effective_deadline,
    should_mask_correctness,
)
from reejudge.modules.problems.interfaces import (
    ContestDeadlineResolverPort,
    ProblemConfigRepositoryPort,
)
from reejudge.modules.problems.repositories import ProblemConfigRepository
from reejudge.modules.submissions.dtos import CustomRunStatusDTO, SubmissionStatusDTO
from reejudge.modules.submissions.helpers import raise_if_submission_exam_locked
from reejudge.modules.submissions.interfaces import (
    CustomRunRepositoryPort,
    SubmissionRepositoryPort,
)
from reejudge.modules.submissions.repositories import (
    CustomRunRepository,
    SubmissionRepository,
)


class StatusPollingService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        submission_repo: SubmissionRepositoryPort | None = None,
        custom_run_repo: CustomRunRepositoryPort | None = None,
        broker: JobBrokerPort | None = None,
        contest_deadline_resolver: ContestDeadlineResolverPort | None = None,
    ) -> None:
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._submission_repo: SubmissionRepositoryPort = (
            submission_repo if submission_repo is not None else SubmissionRepository()
        )
        self._custom_run_repo: CustomRunRepositoryPort = (
            custom_run_repo if custom_run_repo is not None else CustomRunRepository()
        )
        self._broker: JobBrokerPort = broker if broker is not None else RedisStreamsBrokerClient()
        self._contest_deadline_resolver = (
            contest_deadline_resolver
            if contest_deadline_resolver is not None
            else (get_contest_context_resolver() if problem_repo is None else None)
        )

    def get_submission_status(
        self,
        submission_id: int,
        *,
        actor_user_id: int,
        is_staff: bool,
    ) -> SubmissionStatusDTO:
        record = self._submission_repo.get_submission_with_latest_run(submission_id)
        if record is None or record.grading_run_id is None or record.job_id is None:
            raise ResourceNotFoundError(
                "Submission not found.",
                details={"submission_id": submission_id},
            )
        if not is_staff and record.user_id != actor_user_id:
            raise PermissionDeniedError(
                "You do not have permission to view this submission.",
                details={"submission_id": submission_id},
            )

        problem = self._problem_repo.get_by_id(record.problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": record.problem_id},
            )

        now = utc_now()
        if not is_staff and self._contest_deadline_resolver is not None:
            get_session = getattr(self._contest_deadline_resolver, "get_active_exam_session", None)
            session = get_session(actor_user_id, now=now) if callable(get_session) else None
            list_locks = getattr(
                self._contest_deadline_resolver,
                "list_active_exam_bank_locks",
                None,
            )
            locks = tuple(list_locks(now=now)) if callable(list_locks) else ()
            raise_if_submission_exam_locked(
                problem_id=record.problem_id,
                bank_problem_id=record.bank_problem_id or problem.bank_problem_id,
                submitted_at=record.submitted_at,
                locks=locks,
                session=session,
            )

        effective_status = record.status or GradingStatus.PENDING_ENQUEUE.value
        if (
            effective_status == GradingStatus.QUEUED.value
            and self._broker.get_running_status(record.job_id) == GradingStatus.RUNNING.value
        ):
            effective_status = GradingStatus.RUNNING.value

        contest_end = (
            self._contest_deadline_resolver.get_active_contest_end_time(problem.id)
            if self._contest_deadline_resolver is not None
            else None
        )
        effective_deadline = resolve_effective_deadline(
            contest_end_time=contest_end,
            config_due_date=problem.due_date,
        )
        mask = should_mask_correctness(
            show_correctness=problem.show_correctness,
            due_date=effective_deadline,
            now=now,
            is_staff=is_staff,
        )
        masked = mask_verdict_payload(
            verdict=record.verdict,
            raw_score=record.raw_score,
            details_json=record.details_json,
            should_mask=mask,
        )

        return SubmissionStatusDTO(
            submission_id=record.submission_id,
            grading_run_id=record.grading_run_id,
            job_id=record.job_id,
            problem_id=record.problem_id,
            course_id=record.course_id,
            user_id=record.user_id,
            language=record.language,
            status=effective_status,
            verdict=masked.verdict,
            raw_score=masked.raw_score,
            max_time_ms=None if masked.is_masked else record.max_time_ms,
            max_memory_kb=None if masked.is_masked else record.max_memory_kb,
            details_json=masked.details_json,
            is_late=record.is_late,
            is_masked=masked.is_masked,
            submitted_at=record.submitted_at,
            graded_at=record.graded_at,
        )

    def _get_authorized_custom_run(
        self,
        custom_run_id: int,
        *,
        actor_user_id: int,
        is_staff: bool,
    ) -> CustomRunStatusDTO:
        run = self._custom_run_repo.get_by_id(custom_run_id)
        if run is None:
            raise ResourceNotFoundError(
                "Custom run not found.",
                details={"custom_run_id": custom_run_id},
            )
        if not is_staff and run.user_id != actor_user_id:
            raise PermissionDeniedError(
                "You do not have permission to access this custom run.",
                details={"custom_run_id": custom_run_id},
            )
        return run

    def get_custom_run_status(
        self,
        custom_run_id: int,
        *,
        actor_user_id: int,
        is_staff: bool,
    ) -> CustomRunStatusDTO:
        run = self._get_authorized_custom_run(
            custom_run_id,
            actor_user_id=actor_user_id,
            is_staff=is_staff,
        )
        if (
            run.status == GradingStatus.QUEUED.value
            and self._broker.get_running_status(run.job_id) == GradingStatus.RUNNING.value
        ):
            return replace(run, status=GradingStatus.RUNNING.value)
        return run

    def delete_custom_run(
        self,
        custom_run_id: int,
        *,
        actor_user_id: int,
        is_staff: bool,
    ) -> None:
        self._get_authorized_custom_run(
            custom_run_id,
            actor_user_id=actor_user_id,
            is_staff=is_staff,
        )
        self._custom_run_repo.delete_by_id(custom_run_id)

    def resolve_course_id_for_submission(self, submission_id: int) -> str:
        record = self._submission_repo.get_submission_with_latest_run(submission_id)
        return record.course_id if record is not None else ""

    def resolve_course_id_for_custom_run(self, custom_run_id: int) -> str:
        run = self._custom_run_repo.get_by_id(custom_run_id)
        if run is None:
            return ""
        problem = self._problem_repo.get_by_id(run.problem_id)
        return problem.course_id if problem is not None else ""
