from __future__ import annotations

import logging
import re
import uuid
from dataclasses import replace

from django.conf import settings
from django.db import transaction

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import (
    DEFAULT_MAX_ZIP_ARCHIVE_BYTES,
    DEFAULT_MAX_ZIP_EXTRACTED_BYTES,
    DEFAULT_MAX_ZIP_FILES,
)
from reejudge.core.enums import BundleVerificationStatus, JobPriority
from reejudge.core.errors.exceptions import (
    BrokerUnavailableError,
    InvalidPayloadError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from reejudge.core.helpers.time_helper import utc_now_ms
from reejudge.core.interfaces.access_interface import (
    CourseAccessPort,
    OpenEdxOrDjangoAccessAdapter,
    UserLike,
)
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.core.interfaces.storage_interface import BundleStoragePort
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos.bundle_dto import (
    BundleDownloadDTO,
    BundleDTO,
    CopyFromProblemInputDTO,
    CopyFromProblemOutputDTO,
    CreateBundleRecordDTO,
    UploadBundleInputDTO,
)
from reejudge.modules.bundles.helpers.judgels_manifest_helper import (
    MANIFEST_FILENAME,
    build_judgels_manifest,
    extract_checker_language,
    extract_communicator_language,
    repack_bundle_with_manifest,
)
from reejudge.modules.bundles.helpers.verify_checker_message_helper import (
    build_verify_checker_job_message,
    build_verify_communicator_job_message,
)
from reejudge.modules.bundles.helpers.zip_security_helper import validate_zip_archive
from reejudge.modules.bundles.interfaces.bundle_repository_interface import (
    TestcaseBundleRepositoryPort,
)
from reejudge.modules.bundles.repositories.testcase_bundle_repository import (
    TestcaseBundleRepository,
)
from reejudge.modules.problems.dtos.problem_config_dto import (
    ProblemConfigDTO,
    UpdateProblemConfigDTO,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)

logger = logging.getLogger(__name__)
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class BundleService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        bundle_repo: TestcaseBundleRepositoryPort | None = None,
        storage: BundleStoragePort | None = None,
        broker: JobBrokerPort | None = None,
        access_port: CourseAccessPort | None = None,
    ) -> None:
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._bundle_repo: TestcaseBundleRepositoryPort = (
            bundle_repo if bundle_repo is not None else TestcaseBundleRepository()
        )
        self._storage: BundleStoragePort = (
            storage if storage is not None else DjangoBundleStorageAdapter()
        )
        self._broker = broker
        self._access_port: CourseAccessPort = (
            access_port if access_port is not None else OpenEdxOrDjangoAccessAdapter()
        )

    def upload_bundle(self, dto: UploadBundleInputDTO) -> BundleDTO:
        problem = self._require_problem(dto.problem_id)

        max_archive = int(
            getattr(settings, "REEJUDGE_MAX_ZIP_ARCHIVE_BYTES", DEFAULT_MAX_ZIP_ARCHIVE_BYTES)
        )
        max_extracted = int(
            getattr(settings, "REEJUDGE_MAX_ZIP_EXTRACTED_BYTES", DEFAULT_MAX_ZIP_EXTRACTED_BYTES)
        )
        max_files = int(getattr(settings, "REEJUDGE_MAX_ZIP_FILES", DEFAULT_MAX_ZIP_FILES))

        entries = validate_zip_archive(
            dto.archive_bytes,
            max_archive_bytes=max_archive,
            max_extracted_bytes=max_extracted,
            max_files=max_files,
        )
        manifest = build_judgels_manifest(
            [entry.path for entry in entries],
            subtask_points=dto.subtask_points,
            grading_type=problem.grading_type,
        )
        bundle_bytes, sha256 = repack_bundle_with_manifest(dto.archive_bytes, manifest)

        existing = self._bundle_repo.get_by_problem_and_sha256(dto.problem_id, sha256)
        if existing is not None:
            return self._handle_existing_bundle(problem, existing, bundle_bytes)

        checker_language = extract_checker_language(manifest)
        communicator_language = extract_communicator_language(manifest)
        verify_language = communicator_language or checker_language
        verification_status = (
            BundleVerificationStatus.VERIFYING.value
            if verify_language is not None
            else BundleVerificationStatus.READY.value
        )
        file_count = len({entry.path for entry in entries if entry.path != MANIFEST_FILENAME}) + 1

        storage_path = self._storage.save_bundle(dto.problem_id, sha256, bundle_bytes)
        record = CreateBundleRecordDTO(
            problem_id=dto.problem_id,
            sha256=sha256,
            storage_path=storage_path,
            archive_size_bytes=len(bundle_bytes),
            file_count=file_count,
            manifest_json=manifest,
            checker_language=verify_language,
            verification_status=verification_status,
            uploaded_by_user_id=dto.uploaded_by_user_id,
        )

        with transaction.atomic():
            created = self._bundle_repo.create_bundle(record)
            is_active = verification_status == BundleVerificationStatus.READY.value
            if is_active:
                self._problem_repo.set_active_bundle(dto.problem_id, created.id)

        if communicator_language is not None:
            self._enqueue_verify_program(
                created,
                build_verify_communicator_job_message(
                    job_id=str(uuid.uuid4()),
                    bundle_id=created.id,
                    problem=problem,
                    bundle_sha256=created.sha256,
                    communicator_language=communicator_language,
                    enqueued_at_ms=utc_now_ms(),
                ),
                kind_label="VERIFY_COMMUNICATOR",
            )
        elif checker_language is not None:
            self._enqueue_verify_program(
                created,
                build_verify_checker_job_message(
                    job_id=str(uuid.uuid4()),
                    bundle_id=created.id,
                    problem=problem,
                    bundle_sha256=created.sha256,
                    checker_language=checker_language,
                    enqueued_at_ms=utc_now_ms(),
                ),
                kind_label="VERIFY_CHECKER",
            )

        return replace(created, is_active=is_active)

    def copy_from_problem(
        self,
        dto: CopyFromProblemInputDTO,
        *,
        actor_user: UserLike,
    ) -> CopyFromProblemOutputDTO:
        if dto.target_problem_id == dto.source_problem_id:
            raise InvalidPayloadError(
                "Target and source problem_id must differ.",
                details={"problem_id": dto.target_problem_id},
            )

        target = self._require_problem(dto.target_problem_id)
        source = self._require_problem(dto.source_problem_id)

        if not self._access_port.is_course_staff(actor_user, target.course_id):
            raise PermissionDeniedError("Course staff permission is required on target course.")
        if not self._access_port.is_course_staff(actor_user, source.course_id):
            raise PermissionDeniedError("Course staff permission is required on source course.")

        config_update = UpdateProblemConfigDTO(
            mode=source.mode,
            grading_type=source.grading_type,
            scoring_style=source.scoring_style,
            grading_policy=source.grading_policy,
            checker_type=source.checker_type,
            float_epsilon=source.float_epsilon,
            time_limit_ms=source.time_limit_ms,
            memory_limit_kb=source.memory_limit_kb,
            allowed_languages=source.allowed_languages,
            starter_code=dict(source.starter_code),
            max_score=source.max_score,
            completion_threshold=source.completion_threshold,
            max_attempts=source.max_attempts,
            allow_custom_run=source.allow_custom_run,
            show_correctness=source.show_correctness,
            reject_late_submissions=source.reject_late_submissions,
        )

        copied_bundle: BundleDTO | None = None
        with transaction.atomic():
            self._problem_repo.update_config(target.id, config_update)
            if source.active_bundle_id is not None:
                source_bundle = self._bundle_repo.get_by_id(source.active_bundle_id)
                if source_bundle is not None:
                    copied_bundle = self._clone_or_reuse_bundle(
                        target_problem_id=target.id,
                        source_bundle=source_bundle,
                        actor_user_id=dto.actor_user_id,
                    )
                    self._problem_repo.set_active_bundle(target.id, copied_bundle.id)
                    copied_bundle = replace(copied_bundle, is_active=True)

        return CopyFromProblemOutputDTO(
            target_problem_id=target.id,
            source_problem_id=source.id,
            config_copied=True,
            copied_bundle=copied_bundle,
        )

    def get_bundle_stream(self, problem_id: int, sha256: str) -> BundleDownloadDTO:
        if not _SHA256_RE.match(sha256):
            raise InvalidPayloadError(
                "Bundle SHA-256 digest must be a 64-character hexadecimal string.",
                details={"sha256": sha256},
            )
        normalized_sha = sha256.lower()
        bundle = self._bundle_repo.get_by_problem_and_sha256(problem_id, normalized_sha)
        if bundle is None or not self._storage.exists(bundle.storage_path):
            raise ResourceNotFoundError(
                "Testcase bundle not found.",
                details={"problem_id": problem_id, "sha256": normalized_sha},
            )

        stream = self._storage.open_bundle(bundle.storage_path)
        return BundleDownloadDTO(
            problem_id=problem_id,
            sha256=normalized_sha,
            filename=f"problem-{problem_id}-{normalized_sha[:12]}.zip",
            archive_size_bytes=bundle.archive_size_bytes,
            stream=stream,
        )

    def resolve_course_id(self, problem_id: int) -> str:
        problem = self._problem_repo.get_by_id(problem_id)
        return problem.course_id if problem is not None else ""

    def _require_problem(self, problem_id: int) -> ProblemConfigDTO:
        problem = self._problem_repo.get_by_id(problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        return problem

    def _handle_existing_bundle(
        self,
        problem: ProblemConfigDTO,
        existing: BundleDTO,
        bundle_bytes: bytes,
    ) -> BundleDTO:
        if not self._storage.exists(existing.storage_path):
            self._storage.save_bundle(problem.id, existing.sha256, bundle_bytes)
        is_active = problem.active_bundle_id == existing.id
        if existing.verification_status == BundleVerificationStatus.READY.value and not is_active:
            self._problem_repo.set_active_bundle(problem.id, existing.id)
            is_active = True
        return replace(existing, is_active=is_active)

    def _clone_or_reuse_bundle(
        self,
        *,
        target_problem_id: int,
        source_bundle: BundleDTO,
        actor_user_id: int,
    ) -> BundleDTO:
        existing = self._bundle_repo.get_by_problem_and_sha256(
            target_problem_id,
            source_bundle.sha256,
        )
        if existing is not None:
            return existing
        return self._bundle_repo.create_bundle(
            CreateBundleRecordDTO(
                problem_id=target_problem_id,
                sha256=source_bundle.sha256,
                storage_path=source_bundle.storage_path,
                archive_size_bytes=source_bundle.archive_size_bytes,
                file_count=source_bundle.file_count,
                manifest_json=dict(source_bundle.manifest_json),
                checker_language=source_bundle.checker_language,
                verification_status=BundleVerificationStatus.READY.value,
                uploaded_by_user_id=actor_user_id,
            )
        )

    def _enqueue_verify_program(
        self,
        bundle: BundleDTO,
        payload: dict[str, object],
        *,
        kind_label: str,
    ) -> None:
        broker: JobBrokerPort = self._broker or RedisStreamsBrokerClient()
        try:
            broker.enqueue_job(JobPriority.HIGH, payload)
        except BrokerUnavailableError:
            logger.warning(
                "Broker unavailable while enqueueing %s bundle_id=%s",
                kind_label,
                bundle.id,
            )
