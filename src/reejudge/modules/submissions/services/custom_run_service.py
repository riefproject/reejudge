from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from typing import Any

from django.conf import settings
from django.db import transaction

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import (
    DEFAULT_MAX_CUSTOM_INPUT_BYTES,
    DEFAULT_MAX_PENDING_JOBS_PER_USER,
    DEFAULT_MAX_SOURCE_BYTES,
    DEFAULT_PENDING_SLOT_TTL_SECONDS,
)
from reejudge.core.contest_registry import get_contest_context_resolver
from reejudge.core.enums import GradingStatus, ProblemGradingType
from reejudge.core.errors.exceptions import (
    BrokerUnavailableError,
    InvalidPayloadError,
    MaxPendingJobsExceededError,
    NoActiveTestcaseBundleError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from reejudge.core.helpers.time_helper import utc_now, utc_now_ms
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.core.interfaces.storage_interface import BundleStoragePort
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.interfaces import TestcaseBundleRepositoryPort
from reejudge.modules.bundles.repositories import TestcaseBundleRepository
from reejudge.modules.problems.interfaces import (
    ContestDeadlineResolverPort,
    ProblemConfigRepositoryPort,
)
from reejudge.modules.problems.repositories import ProblemConfigRepository
from reejudge.modules.submissions.dtos import CustomRunInputDTO, CustomRunOutputDTO
from reejudge.modules.submissions.helpers import (
    build_custom_run_job_message,
    determine_submit_priority,
    extract_output_only_inputs_zip,
    extract_sample_testcases,
    raise_if_exam_bank_locked,
    raise_if_exam_session_conflicts,
    raise_if_exam_window_blocked,
    validate_allowed_language,
    validate_custom_input,
    validate_source_code,
)
from reejudge.modules.submissions.interfaces import CustomRunRepositoryPort
from reejudge.modules.submissions.repositories import CustomRunRepository

logger = logging.getLogger(__name__)


class CustomRunService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        bundle_repo: TestcaseBundleRepositoryPort | None = None,
        custom_run_repo: CustomRunRepositoryPort | None = None,
        broker: JobBrokerPort | None = None,
        storage: BundleStoragePort | None = None,
        contest_deadline_resolver: ContestDeadlineResolverPort | None = None,
    ) -> None:
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._bundle_repo: TestcaseBundleRepositoryPort = (
            bundle_repo if bundle_repo is not None else TestcaseBundleRepository()
        )
        self._custom_run_repo: CustomRunRepositoryPort = (
            custom_run_repo if custom_run_repo is not None else CustomRunRepository()
        )
        self._broker: JobBrokerPort = broker if broker is not None else RedisStreamsBrokerClient()
        self._storage: BundleStoragePort = (
            storage if storage is not None else DjangoBundleStorageAdapter()
        )
        self._contest_deadline_resolver = (
            contest_deadline_resolver
            if contest_deadline_resolver is not None
            else (get_contest_context_resolver() if problem_repo is None else None)
        )

    def run_custom(self, dto: CustomRunInputDTO) -> CustomRunOutputDTO:
        max_source_bytes = int(
            getattr(settings, "REEJUDGE_MAX_SOURCE_BYTES", DEFAULT_MAX_SOURCE_BYTES)
        )
        max_input_bytes = int(
            getattr(settings, "REEJUDGE_MAX_CUSTOM_INPUT_BYTES", DEFAULT_MAX_CUSTOM_INPUT_BYTES)
        )
        validate_source_code(dto.source_code, max_bytes=max_source_bytes)
        validate_custom_input(dto.custom_input, max_bytes=max_input_bytes)

        problem = self._problem_repo.get_by_id(dto.problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": dto.problem_id},
            )
        if problem.grading_type == ProblemGradingType.OUTPUT_ONLY.value:
            raise PermissionDeniedError(
                "Custom run is not supported for OUTPUT_ONLY problems.",
                details={"problem_id": dto.problem_id, "grading_type": problem.grading_type},
            )
        now = utc_now()
        if not dto.is_staff:
            self._check_exam_window(
                problem.id,
                bank_problem_id=problem.bank_problem_id,
                user_id=dto.user_id,
                contest_id=dto.contest_id,
                now=now,
                allow_after_end=False,
            )
        effective_allow_custom_run = problem.allow_custom_run
        get_custom_run = getattr(
            self._contest_deadline_resolver,
            "get_effective_allow_custom_run",
            None,
        )
        if callable(get_custom_run):
            override_custom = get_custom_run(
                problem.id,
                user_id=dto.user_id,
                contest_id=dto.contest_id,
                now=now,
            )
            if override_custom is not None:
                effective_allow_custom_run = bool(override_custom)
        if not effective_allow_custom_run:
            raise PermissionDeniedError(
                "Custom run is disabled for this problem.",
                details={"problem_id": dto.problem_id},
            )
        effective_languages = problem.allowed_languages
        get_langs = getattr(
            self._contest_deadline_resolver,
            "get_effective_allowed_languages",
            None,
        )
        if callable(get_langs):
            override = get_langs(
                problem.id,
                user_id=dto.user_id,
                contest_id=dto.contest_id,
                now=now,
            )
            if override:
                effective_languages = tuple(override)
        validate_allowed_language(dto.language, effective_languages)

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
                now_sec=int(utc_now().timestamp()),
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
                "Broker unavailable during custom run slot reservation",
                extra={"problem_id": problem.id, "job_id": job_id},
            )

        try:
            with transaction.atomic():
                output = self._custom_run_repo.create_custom_run(
                    job_id=job_id,
                    problem_id=problem.id,
                    user_id=dto.user_id,
                    language=dto.language,
                    source_code=dto.source_code,
                    custom_input=dto.custom_input,
                )
        except Exception:
            if slot_reserved:
                self._safe_release_slot(dto.user_id, job_id)
            raise

        bundle_sha256: str | None = None
        if (
            problem.grading_type == ProblemGradingType.FUNCTIONAL.value
            and problem.active_bundle_id is not None
        ):
            bundle = self._bundle_repo.get_by_id(problem.active_bundle_id)
            if bundle is not None:
                bundle_sha256 = bundle.sha256

        priority = determine_submit_priority(problem_mode=problem.mode, is_custom_run=True)
        payload = build_custom_run_job_message(
            job_id=job_id,
            custom_run_id=output.custom_run_id,
            problem=problem,
            language=dto.language,
            source_code=dto.source_code,
            custom_input=dto.custom_input,
            enqueued_at_ms=utc_now_ms(),
            bundle_sha256=bundle_sha256,
        )
        try:
            msg_id = self._broker.enqueue_job(priority, payload)
            updated = self._custom_run_repo.mark_queued_if_pending(output.custom_run_id, msg_id)
            if updated > 0:
                return replace(output, status=GradingStatus.QUEUED.value)
        except BrokerUnavailableError:
            logger.warning(
                "Broker enqueue failed for custom run; leaving PENDING_ENQUEUE",
                extra={"custom_run_id": output.custom_run_id, "job_id": job_id},
            )
        return output

    def get_sample_testcases(
        self,
        problem_id: int,
        *,
        is_staff: bool = False,
        contest_id: int | None = None,
        user_id: int | None = None,
    ) -> list[dict[str, Any]]:
        problem = self._problem_repo.get_by_id(problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        if not is_staff:
            self._check_exam_window(
                problem.id,
                bank_problem_id=problem.bank_problem_id,
                user_id=user_id,
                contest_id=contest_id,
                now=utc_now(),
                allow_after_end=True,
            )
        if problem.active_bundle_id is None:
            return []
        bundle = self._bundle_repo.get_by_id(problem.active_bundle_id)
        if bundle is None or not self._storage.exists(bundle.storage_path):
            return []
        with self._storage.open_bundle(bundle.storage_path) as stream:
            zip_bytes = stream.read()
        return extract_sample_testcases(zip_bytes, bundle.manifest_json)

    def get_output_only_inputs_zip(
        self,
        problem_id: int,
        *,
        is_staff: bool = False,
        contest_id: int | None = None,
        user_id: int | None = None,
    ) -> bytes:
        problem = self._problem_repo.get_by_id(problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        if not is_staff:
            self._check_exam_window(
                problem.id,
                bank_problem_id=problem.bank_problem_id,
                user_id=user_id,
                contest_id=contest_id,
                now=utc_now(),
                allow_after_end=True,
            )
        if problem.grading_type != ProblemGradingType.OUTPUT_ONLY.value:
            raise InvalidPayloadError(
                "Public input archive is only available for OUTPUT_ONLY problems.",
                details={"problem_id": problem_id, "grading_type": problem.grading_type},
            )
        if problem.active_bundle_id is None:
            raise NoActiveTestcaseBundleError(
                "Problem does not have an active published test case bundle.",
                details={"problem_id": problem_id},
            )
        bundle = self._bundle_repo.get_by_id(problem.active_bundle_id)
        if bundle is None or not self._storage.exists(bundle.storage_path):
            raise NoActiveTestcaseBundleError(
                "Active test case bundle record could not be found.",
                details={"problem_id": problem_id},
            )
        with self._storage.open_bundle(bundle.storage_path) as stream:
            zip_bytes = stream.read()
        return extract_output_only_inputs_zip(zip_bytes, bundle.manifest_json)

    def resolve_course_id(self, problem_id: int) -> str:
        problem = self._problem_repo.get_by_id(problem_id)
        return problem.course_id if problem is not None else ""

    def _check_exam_window(
        self,
        problem_id: int,
        *,
        bank_problem_id: int | None,
        user_id: int | None,
        contest_id: int | None,
        now: object,
        allow_after_end: bool,
    ) -> None:
        resolver = self._contest_deadline_resolver
        if resolver is None:
            return
        get_block = getattr(resolver, "get_exam_window_block", None)
        if callable(get_block):
            raise_if_exam_window_blocked(
                get_block(problem_id, contest_id=contest_id, user_id=user_id, now=now),
                allow_after_end=allow_after_end,
            )
        if user_id is not None:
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
