from __future__ import annotations

import logging
import uuid
from dataclasses import replace

from django.conf import settings
from django.db import transaction

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import (
    DEFAULT_MAX_PENDING_JOBS_PER_USER,
    DEFAULT_MAX_SOURCE_BYTES,
    DEFAULT_PENDING_SLOT_TTL_SECONDS,
)
from reejudge.core.contest_registry import get_contest_context_resolver
from reejudge.core.enums import GradingStatus, ProblemGradingType
from reejudge.core.errors.exceptions import (
    BrokerUnavailableError,
    MaxAttemptsExceededError,
    MaxPendingJobsExceededError,
    NoActiveTestcaseBundleError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from reejudge.core.helpers.time_helper import utc_now, utc_now_ms
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.modules.bundles.interfaces import TestcaseBundleRepositoryPort
from reejudge.modules.bundles.repositories import TestcaseBundleRepository
from reejudge.modules.problems.helpers import (
    is_submission_late,
    resolve_effective_deadline,
)
from reejudge.modules.problems.interfaces import (
    ContestDeadlineResolverPort,
    ProblemConfigRepositoryPort,
)
from reejudge.modules.problems.repositories import ProblemConfigRepository
from reejudge.modules.submissions.dtos import SubmitCodeInputDTO, SubmitCodeOutputDTO
from reejudge.modules.submissions.helpers import (
    build_submit_job_message,
    compute_source_sha256,
    determine_submit_priority,
    raise_if_exam_bank_locked,
    raise_if_exam_session_conflicts,
    raise_if_exam_window_blocked,
    validate_allowed_language,
    validate_source_code,
)
from reejudge.modules.submissions.interfaces import SubmissionRepositoryPort
from reejudge.modules.submissions.repositories import SubmissionRepository

logger = logging.getLogger(__name__)


class SubmissionService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        bundle_repo: TestcaseBundleRepositoryPort | None = None,
        submission_repo: SubmissionRepositoryPort | None = None,
        broker: JobBrokerPort | None = None,
        contest_deadline_resolver: ContestDeadlineResolverPort | None = None,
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
        self._contest_deadline_resolver = (
            contest_deadline_resolver
            if contest_deadline_resolver is not None
            else (get_contest_context_resolver() if problem_repo is None else None)
        )

    def submit_code(self, dto: SubmitCodeInputDTO) -> SubmitCodeOutputDTO:
        max_source_bytes = int(
            getattr(settings, "REEJUDGE_MAX_SOURCE_BYTES", DEFAULT_MAX_SOURCE_BYTES)
        )
        source_size_bytes = validate_source_code(dto.source_code, max_bytes=max_source_bytes)

        problem = self._problem_repo.get_by_id(dto.problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": dto.problem_id},
            )
        if problem.active_bundle_id is None:
            raise NoActiveTestcaseBundleError(
                "Problem does not have an active published test case bundle.",
                details={"problem_id": dto.problem_id},
            )
        bundle = self._bundle_repo.get_by_id(problem.active_bundle_id)
        if bundle is None:
            raise NoActiveTestcaseBundleError(
                "Active test case bundle record could not be found.",
                details={"problem_id": dto.problem_id},
            )

        submitted_at = utc_now()
        if not dto.is_staff:
            self._enforce_exam_guards(
                problem_id=problem.id,
                bank_problem_id=problem.bank_problem_id,
                user_id=dto.user_id,
                contest_id=dto.contest_id,
                now=submitted_at,
            )
        if problem.grading_type != ProblemGradingType.OUTPUT_ONLY.value:
            effective_languages = self._resolve_effective_languages(
                problem.id,
                problem.allowed_languages,
                user_id=dto.user_id,
                contest_id=dto.contest_id,
                now=submitted_at,
            )
            validate_allowed_language(dto.language, effective_languages)

        contest_end = (
            self._contest_deadline_resolver.get_active_contest_end_time(problem.id)
            if self._contest_deadline_resolver is not None
            else None
        )
        effective_deadline = resolve_effective_deadline(
            contest_end_time=contest_end,
            config_due_date=problem.due_date,
            xblock_due_date=dto.xblock_due_date,
        )
        late = is_submission_late(submitted_at, effective_deadline)
        if late and problem.reject_late_submissions and not dto.is_staff:
            raise PermissionDeniedError(
                "Late submissions are not accepted for this problem.",
                details={"problem_id": problem.id},
            )

        job_id = str(uuid.uuid4())
        max_pending = int(
            getattr(
                settings,
                "REEJUDGE_MAX_PENDING_JOBS_PER_USER",
                DEFAULT_MAX_PENDING_JOBS_PER_USER,
            )
        )
        slot_ttl = int(
            getattr(
                settings,
                "REEJUDGE_PENDING_SLOT_TTL_SECONDS",
                DEFAULT_PENDING_SLOT_TTL_SECONDS,
            )
        )

        slot_reserved = False
        try:
            reserved = self._broker.reserve_pending_slot(
                user_id=dto.user_id,
                job_id=job_id,
                now_sec=int(submitted_at.timestamp()),
                max_pending=max_pending,
                ttl_sec=slot_ttl,
            )
            if not reserved:
                raise MaxPendingJobsExceededError(
                    "Too many pending grading jobs.",
                    details={"max_pending_jobs": max_pending},
                )
            slot_reserved = True
        except BrokerUnavailableError:
            logger.warning(
                "Broker unavailable during slot reservation; continuing with PENDING_ENQUEUE",
                extra={"problem_id": problem.id, "job_id": job_id},
            )

        priority = determine_submit_priority(problem_mode=problem.mode)
        source_sha256 = compute_source_sha256(dto.source_code)

        try:
            with transaction.atomic():
                if problem.max_attempts is not None and not late and not dto.is_staff:
                    score = self._submission_repo.lock_or_create_user_score(
                        problem.id,
                        dto.user_id,
                        max_score=problem.max_score,
                    )
                    in_flight = self._submission_repo.count_in_flight_official(
                        problem.id,
                        dto.user_id,
                    )
                    if score.official_attempt_count + in_flight >= problem.max_attempts:
                        raise MaxAttemptsExceededError(
                            "Maximum number of official attempts has been reached.",
                            details={"max_attempts": problem.max_attempts},
                        )

                output = self._submission_repo.create_official_submission_with_run(
                    problem_id=problem.id,
                    course_id=problem.course_id,
                    user_id=dto.user_id,
                    language=dto.language,
                    source_code=dto.source_code,
                    source_size_bytes=source_size_bytes,
                    source_sha256=source_sha256,
                    bundle_id=bundle.id,
                    job_id=job_id,
                    priority=priority.value,
                    is_late=late,
                    is_staff_submission=dto.is_staff,
                    submitted_at=submitted_at,
                )
        except Exception:
            if slot_reserved:
                self._safe_release_slot(dto.user_id, job_id)
            raise

        payload = build_submit_job_message(
            job_id=job_id,
            submission_id=output.submission_id,
            grading_run_id=output.grading_run_id,
            problem=problem,
            bundle_sha256=bundle.sha256,
            checker_language=bundle.checker_language,
            language=dto.language,
            source_code=dto.source_code,
            enqueued_at_ms=utc_now_ms(),
        )
        try:
            msg_id = self._broker.enqueue_job(priority, payload)
            updated = self._submission_repo.mark_run_queued_if_pending(
                output.grading_run_id,
                msg_id,
            )
            if updated > 0:
                return replace(output, status=GradingStatus.QUEUED.value)
        except BrokerUnavailableError:
            logger.warning(
                "Broker enqueue failed; leaving run as PENDING_ENQUEUE for reconciler",
                extra={
                    "submission_id": output.submission_id,
                    "grading_run_id": output.grading_run_id,
                    "job_id": job_id,
                },
            )
        return output

    def resolve_course_id(self, problem_id: int) -> str:
        problem = self._problem_repo.get_by_id(problem_id)
        return problem.course_id if problem is not None else ""

    def _resolve_effective_languages(
        self,
        problem_id: int,
        problem_languages: tuple[str, ...],
        *,
        user_id: int | None,
        contest_id: int | None,
        now: object,
    ) -> tuple[str, ...]:
        resolver = self._contest_deadline_resolver
        get_langs = getattr(resolver, "get_effective_allowed_languages", None)
        if callable(get_langs):
            override = get_langs(
                problem_id,
                user_id=user_id,
                contest_id=contest_id,
                now=now,
            )
            if override:
                return tuple(override)
        return problem_languages

    def _enforce_exam_guards(
        self,
        *,
        problem_id: int,
        bank_problem_id: int | None,
        user_id: int,
        contest_id: int | None,
        now: object,
    ) -> None:
        resolver = self._contest_deadline_resolver
        if resolver is None:
            return
        get_block = getattr(resolver, "get_exam_window_block", None)
        if callable(get_block):
            raise_if_exam_window_blocked(
                get_block(problem_id, contest_id=contest_id, user_id=user_id, now=now),
                allow_after_end=False,
            )
        activate = getattr(resolver, "activate_or_get_exam_session", None)
        if callable(activate):
            session = activate(user_id, problem_id, contest_id=contest_id, now=now)
            raise_if_exam_session_conflicts(session, problem_id=problem_id)
        list_locks = getattr(resolver, "list_active_exam_bank_locks", None)
        if callable(list_locks):
            raise_if_exam_bank_locked(
                problem_id=problem_id,
                bank_problem_id=bank_problem_id,
                locks=list_locks(now=now),
            )

    def _safe_release_slot(self, user_id: int, job_id: str) -> None:
        try:
            self._broker.release_pending_slot(user_id=user_id, job_id=job_id)
        except BrokerUnavailableError:
            logger.warning("Failed to rollback pending slot", extra={"job_id": job_id})
