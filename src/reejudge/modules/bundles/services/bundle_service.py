from __future__ import annotations

import logging
import re
import uuid
from dataclasses import replace
from pathlib import PurePosixPath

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
    ConflictError,
    InvalidPayloadError,
    InvalidZipArchiveError,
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
    BundleFileContentDTO,
    BundleFileDownloadDTO,
    BundleFileEntryDTO,
    BundleFileListDTO,
    BundleGradingTargetDTO,
    CopyFromProblemInputDTO,
    CopyFromProblemOutputDTO,
    CreateBundleRecordDTO,
    DeleteBankBundleFileInputDTO,
    DeleteBundleFileInputDTO,
    UploadBankBundleFileInputDTO,
    UploadBankBundleInputDTO,
    UploadBundleFileInputDTO,
    UploadBundleInputDTO,
)
from reejudge.modules.bundles.helpers.bundle_file_helper import (
    MAX_BUNDLE_FILE_PREVIEW_BYTES,
    classify_bundle_file,
    encode_file_preview,
    is_file_in_scope,
    list_zip_file_entries,
    merge_scoped_files,
    normalize_bundle_entry_path,
    normalize_uploaded_bundle_file_path,
    read_zip_archive_files,
    read_zip_file,
    validate_file_collection_update,
)
from reejudge.modules.bundles.helpers.judgels_manifest_helper import (
    MANIFEST_FILENAME,
    build_judgels_manifest,
    extract_checker_language,
    extract_communicator_language,
    repack_bundle_with_manifest,
    repack_files_with_manifest,
    resolve_applicable_subtask_points,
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
from reejudge.modules.problems.dtos.bank_problem_dto import GradingSpecDTO
from reejudge.modules.problems.dtos.problem_config_dto import (
    ProblemConfigDTO,
    UpdateProblemConfigDTO,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)
from reejudge.modules.problems.services.bank_problem_service import BankProblemService

logger = logging.getLogger(__name__)
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _target_from_problem(problem: ProblemConfigDTO) -> BundleGradingTargetDTO:
    return BundleGradingTargetDTO(
        grading_spec_id=problem.effective_grading_spec_id,
        active_bundle_id=problem.active_bundle_id,
        grading_type=problem.grading_type,
        scoring_style=problem.scoring_style,
        checker_type=problem.checker_type,
        float_epsilon=problem.float_epsilon,
        time_limit_ms=problem.time_limit_ms,
        memory_limit_kb=problem.memory_limit_kb,
        max_score=problem.max_score,
        problem_id=problem.id,
        storage_scope_id=problem.id,
    )


def _target_from_spec(spec: GradingSpecDTO) -> BundleGradingTargetDTO:
    return BundleGradingTargetDTO(
        grading_spec_id=spec.id,
        active_bundle_id=spec.active_bundle_id,
        grading_type=spec.grading_type,
        scoring_style=spec.scoring_style,
        checker_type=spec.checker_type,
        float_epsilon=spec.float_epsilon,
        time_limit_ms=spec.time_limit_ms,
        memory_limit_kb=spec.memory_limit_kb,
        max_score=100.0,
        problem_id=0,
        storage_scope_id=spec.id,
    )


class BundleService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        bundle_repo: TestcaseBundleRepositoryPort | None = None,
        storage: BundleStoragePort | None = None,
        broker: JobBrokerPort | None = None,
        access_port: CourseAccessPort | None = None,
        bank_service: BankProblemService | None = None,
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
        self._bank_service = bank_service

    def _get_bank_service(self) -> BankProblemService:
        if self._bank_service is None:
            self._bank_service = BankProblemService(
                problem_repo=self._problem_repo,
                access_port=self._access_port,
            )
        return self._bank_service

    def upload_bundle(self, dto: UploadBundleInputDTO) -> BundleDTO:
        problem = self._require_problem(dto.problem_id)
        self._assert_bundle_writable(problem)
        return self._upload_bundle_for_target(
            target=_target_from_problem(problem),
            archive_bytes=dto.archive_bytes,
            uploaded_by_user_id=dto.uploaded_by_user_id,
            subtask_points=dto.subtask_points,
            merge_scope=getattr(dto, "merge_scope", None),
        )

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
        self._assert_bundle_writable(target)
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
                        target_problem=target,
                        source_bundle=source_bundle,
                        actor_user_id=dto.actor_user_id,
                    )
                    self._problem_repo.set_active_bundle(target.id, copied_bundle.id)
                    copied_bundle = replace(copied_bundle, problem_id=target.id, is_active=True)

        return CopyFromProblemOutputDTO(
            target_problem_id=target.id,
            source_problem_id=source.id,
            config_copied=True,
            copied_bundle=copied_bundle,
        )

    def upload_bundle_file(self, dto: UploadBundleFileInputDTO) -> BundleDTO:
        if dto.bundle_id is not None:
            problem, bundle, zip_bytes = self._require_bundle_zip(dto.problem_id, dto.bundle_id)
            self._assert_bundle_writable(problem)
            files = read_zip_archive_files(zip_bytes)
            base_manifest: dict[str, object] = bundle.manifest_json
        else:
            problem, files, base_manifest = self._load_latest_problem_files(dto.problem_id)
            self._assert_bundle_writable(problem)

        normalized_path = normalize_uploaded_bundle_file_path(dto.path)
        validate_file_collection_update(
            files,
            normalized_path,
            dto.file_bytes,
            max_files=int(getattr(settings, "REEJUDGE_MAX_ZIP_FILES", DEFAULT_MAX_ZIP_FILES)),
            max_extracted_bytes=int(
                getattr(
                    settings,
                    "REEJUDGE_MAX_ZIP_EXTRACTED_BYTES",
                    DEFAULT_MAX_ZIP_EXTRACTED_BYTES,
                )
            ),
        )
        files[normalized_path] = dto.file_bytes
        return self._rebuild_bundle_from_files(
            problem=problem,
            base_manifest=base_manifest,
            files=files,
            uploaded_by_user_id=dto.uploaded_by_user_id,
        )

    def get_active_or_latest_manifest(self, problem_id: int) -> dict[str, object]:
        problem = self._require_problem(problem_id)
        if problem.active_bundle_id is not None:
            active = self._bundle_repo.get_by_id(problem.active_bundle_id)
            if active is not None:
                return active.manifest_json
        existing = self._bundle_repo.list_for_problem(problem_id)
        return existing[0].manifest_json if existing else {}

    def load_active_or_latest_files(
        self,
        problem_id: int,
    ) -> tuple[dict[str, bytes], dict[str, object]]:
        problem = self._require_problem(problem_id)
        target = None
        if problem.active_bundle_id is not None:
            target = self._bundle_repo.get_by_id(problem.active_bundle_id)
        if target is None:
            existing = self._bundle_repo.list_for_problem(problem_id)
            target = existing[0] if existing else None
        if target is None or not self._storage.exists(target.storage_path):
            return {}, {}
        with self._storage.open_bundle(target.storage_path) as stream:
            zip_bytes = stream.read()
        return read_zip_archive_files(zip_bytes), target.manifest_json

    def persist_manifest_bundle(
        self,
        *,
        problem: ProblemConfigDTO,
        bundle_bytes: bytes,
        sha256: str,
        manifest: dict[str, object],
        file_count: int,
        uploaded_by_user_id: int,
        require_verification: bool = True,
    ) -> BundleDTO:
        return self._persist_bundle(
            problem=problem,
            bundle_bytes=bundle_bytes,
            sha256=sha256,
            manifest=manifest,
            file_count=file_count,
            uploaded_by_user_id=uploaded_by_user_id,
            require_verification=require_verification,
        )

    def _load_latest_problem_files(
        self,
        problem_id: int,
    ) -> tuple[ProblemConfigDTO, dict[str, bytes], dict[str, object]]:
        problem = self._require_problem(problem_id)
        existing_bundles = self._bundle_repo.list_for_problem(problem_id)
        latest = existing_bundles[0] if existing_bundles else None
        if latest is None or not self._storage.exists(latest.storage_path):
            return problem, {}, {}
        with self._storage.open_bundle(latest.storage_path) as stream:
            zip_bytes = stream.read()
        return problem, read_zip_archive_files(zip_bytes), latest.manifest_json

    def delete_bundle_file(self, dto: DeleteBundleFileInputDTO) -> BundleDTO:
        problem, bundle, zip_bytes = self._require_bundle_zip(dto.problem_id, dto.bundle_id)
        self._assert_bundle_writable(problem)
        files = read_zip_archive_files(zip_bytes)
        if dto.scope is not None:
            remaining = {
                path: data for path, data in files.items() if not is_file_in_scope(path, dto.scope)
            }
            if len(remaining) == len(files):
                return replace(bundle, is_active=(problem.active_bundle_id == bundle.id))
            return self._rebuild_bundle_from_files(
                problem=problem,
                base_manifest=bundle.manifest_json,
                files=remaining,
                uploaded_by_user_id=dto.uploaded_by_user_id,
            )

        if not dto.path:
            raise InvalidPayloadError(
                "Either 'path' or 'scope' is required.",
                details={"fields": ["path", "scope"]},
            )
        normalized_path = normalize_uploaded_bundle_file_path(dto.path)
        if normalized_path not in files:
            raise ResourceNotFoundError(
                "Bundle file not found.",
                details={
                    "problem_id": dto.problem_id,
                    "bundle_id": dto.bundle_id,
                    "path": dto.path,
                },
            )
        del files[normalized_path]
        return self._rebuild_bundle_from_files(
            problem=problem,
            base_manifest=bundle.manifest_json,
            files=files,
            uploaded_by_user_id=dto.uploaded_by_user_id,
        )

    def upload_bank_bundle(
        self,
        user: UserLike,
        dto: UploadBankBundleInputDTO,
    ) -> BundleDTO:
        bank = self._get_bank_service().require_editable_bank_problem(user, dto.bank_problem_id)
        target = _target_from_spec(bank.default_grading_spec)
        return self._upload_bundle_for_target(
            target=target,
            archive_bytes=dto.archive_bytes,
            uploaded_by_user_id=dto.uploaded_by_user_id,
            subtask_points=dto.subtask_points,
            merge_scope=dto.merge_scope,
        )

    def upload_bank_bundle_file(
        self,
        user: UserLike,
        dto: UploadBankBundleFileInputDTO,
    ) -> BundleDTO:
        bank = self._get_bank_service().require_editable_bank_problem(user, dto.bank_problem_id)
        target = _target_from_spec(bank.default_grading_spec)
        if dto.bundle_id is not None:
            bundle, zip_bytes = self._require_spec_bundle_zip(
                target.grading_spec_id,
                dto.bundle_id,
                bank_problem_id=dto.bank_problem_id,
            )
            files = read_zip_archive_files(zip_bytes)
            base_manifest: dict[str, object] = bundle.manifest_json
        else:
            files, base_manifest = self._load_latest_spec_files(
                target.grading_spec_id,
                target.active_bundle_id,
            )

        normalized_path = normalize_uploaded_bundle_file_path(dto.path)
        validate_file_collection_update(
            files,
            normalized_path,
            dto.file_bytes,
            max_files=int(getattr(settings, "REEJUDGE_MAX_ZIP_FILES", DEFAULT_MAX_ZIP_FILES)),
            max_extracted_bytes=int(
                getattr(
                    settings,
                    "REEJUDGE_MAX_ZIP_EXTRACTED_BYTES",
                    DEFAULT_MAX_ZIP_EXTRACTED_BYTES,
                )
            ),
        )
        files[normalized_path] = dto.file_bytes
        return self._rebuild_bundle_from_files_for_target(
            target=target,
            base_manifest=base_manifest,
            files=files,
            uploaded_by_user_id=dto.uploaded_by_user_id,
        )

    def delete_bank_bundle_file(
        self,
        user: UserLike,
        dto: DeleteBankBundleFileInputDTO,
    ) -> BundleDTO:
        bank = self._get_bank_service().require_editable_bank_problem(user, dto.bank_problem_id)
        target = _target_from_spec(bank.default_grading_spec)
        bundle, zip_bytes = self._require_spec_bundle_zip(
            target.grading_spec_id,
            dto.bundle_id,
            bank_problem_id=dto.bank_problem_id,
        )
        files = read_zip_archive_files(zip_bytes)
        if dto.scope is not None:
            remaining = {
                path: data for path, data in files.items() if not is_file_in_scope(path, dto.scope)
            }
            if len(remaining) == len(files):
                return replace(bundle, is_active=(target.active_bundle_id == bundle.id))
            return self._rebuild_bundle_from_files_for_target(
                target=target,
                base_manifest=bundle.manifest_json,
                files=remaining,
                uploaded_by_user_id=dto.uploaded_by_user_id,
            )

        if not dto.path:
            raise InvalidPayloadError(
                "Either 'path' or 'scope' is required.",
                details={"fields": ["path", "scope"]},
            )
        normalized_path = normalize_uploaded_bundle_file_path(dto.path)
        if normalized_path not in files:
            raise ResourceNotFoundError(
                "Bundle file not found.",
                details={
                    "bank_problem_id": dto.bank_problem_id,
                    "bundle_id": dto.bundle_id,
                    "path": dto.path,
                },
            )
        del files[normalized_path]
        return self._rebuild_bundle_from_files_for_target(
            target=target,
            base_manifest=bundle.manifest_json,
            files=files,
            uploaded_by_user_id=dto.uploaded_by_user_id,
        )

    def list_bank_bundle_files(
        self,
        user: UserLike,
        bank_problem_id: int,
        bundle_id: int,
    ) -> BundleFileListDTO:
        bank = self._get_bank_service().require_readable_bank_problem(user, bank_problem_id)
        spec = bank.default_grading_spec
        bundle, zip_bytes = self._require_spec_bundle_zip(
            spec.id,
            bundle_id,
            bank_problem_id=bank_problem_id,
        )
        files = [
            BundleFileEntryDTO(
                path=path,
                size_bytes=size_bytes,
                category=classify_bundle_file(path),
            )
            for path, size_bytes in list_zip_file_entries(zip_bytes)
        ]
        return BundleFileListDTO(
            bundle_id=bundle.id,
            problem_id=0,
            sha256=bundle.sha256,
            verification_status=bundle.verification_status,
            is_active=spec.active_bundle_id == bundle.id,
            files=files,
        )

    def get_bank_bundle_file_content(
        self,
        user: UserLike,
        bank_problem_id: int,
        bundle_id: int,
        path: str,
    ) -> BundleFileContentDTO:
        bank = self._get_bank_service().require_readable_bank_problem(user, bank_problem_id)
        _, zip_bytes = self._require_spec_bundle_zip(
            bank.default_grading_spec.id,
            bundle_id,
            bank_problem_id=bank_problem_id,
        )
        raw, full_size, is_truncated = read_zip_file(
            zip_bytes,
            path,
            max_bytes=MAX_BUNDLE_FILE_PREVIEW_BYTES,
        )
        encoding, content = encode_file_preview(raw, is_truncated=is_truncated)
        return BundleFileContentDTO(
            path=normalize_bundle_entry_path(path),
            size_bytes=full_size,
            preview_size_bytes=len(raw),
            is_truncated=is_truncated,
            encoding=encoding,
            content=content,
        )

    def download_bank_bundle_file(
        self,
        user: UserLike,
        bank_problem_id: int,
        bundle_id: int,
        path: str,
    ) -> BundleFileDownloadDTO:
        bank = self._get_bank_service().require_readable_bank_problem(user, bank_problem_id)
        _, zip_bytes = self._require_spec_bundle_zip(
            bank.default_grading_spec.id,
            bundle_id,
            bank_problem_id=bank_problem_id,
        )
        raw, _, _ = read_zip_file(zip_bytes, path)
        normalized_path = normalize_bundle_entry_path(path)
        filename = PurePosixPath(normalized_path).name or f"bundle-{bundle_id}-file"
        return BundleFileDownloadDTO(
            path=normalized_path,
            filename=filename,
            content=raw,
        )

    def get_active_or_latest_manifest_for_spec(
        self,
        grading_spec_id: int,
        active_bundle_id: int | None,
    ) -> dict[str, object]:
        if active_bundle_id is not None:
            active = self._bundle_repo.get_by_id(active_bundle_id)
            if active is not None:
                return active.manifest_json
        existing = self._bundle_repo.list_for_spec(grading_spec_id)
        return existing[0].manifest_json if existing else {}

    def load_active_or_latest_files_for_spec(
        self,
        grading_spec_id: int,
        active_bundle_id: int | None,
    ) -> tuple[dict[str, bytes], dict[str, object]]:
        return self._load_latest_spec_files(grading_spec_id, active_bundle_id)

    def persist_manifest_bundle_for_spec(
        self,
        *,
        spec: GradingSpecDTO,
        bundle_bytes: bytes,
        sha256: str,
        manifest: dict[str, object],
        file_count: int,
        uploaded_by_user_id: int,
        require_verification: bool = True,
    ) -> BundleDTO:
        return self._persist_bundle_for_target(
            target=_target_from_spec(spec),
            bundle_bytes=bundle_bytes,
            sha256=sha256,
            manifest=manifest,
            file_count=file_count,
            uploaded_by_user_id=uploaded_by_user_id,
            require_verification=require_verification,
        )

    def _upload_bundle_for_target(
        self,
        *,
        target: BundleGradingTargetDTO,
        archive_bytes: bytes,
        uploaded_by_user_id: int,
        subtask_points: dict[int, float] | None = None,
        merge_scope: str | None = None,
    ) -> BundleDTO:
        max_archive = int(
            getattr(settings, "REEJUDGE_MAX_ZIP_ARCHIVE_BYTES", DEFAULT_MAX_ZIP_ARCHIVE_BYTES)
        )
        max_extracted = int(
            getattr(settings, "REEJUDGE_MAX_ZIP_EXTRACTED_BYTES", DEFAULT_MAX_ZIP_EXTRACTED_BYTES)
        )
        max_files = int(getattr(settings, "REEJUDGE_MAX_ZIP_FILES", DEFAULT_MAX_ZIP_FILES))

        entries = validate_zip_archive(
            archive_bytes,
            max_archive_bytes=max_archive,
            max_extracted_bytes=max_extracted,
            max_files=max_files,
        )
        if merge_scope is not None:
            if target.problem_id > 0:
                _, existing_files, base_manifest = self._load_latest_problem_files(
                    target.problem_id
                )
            else:
                existing_files, base_manifest = self._load_latest_spec_files(
                    target.grading_spec_id,
                    target.active_bundle_id,
                )
            uploaded_files = read_zip_archive_files(archive_bytes)
            merged_files = merge_scoped_files(
                existing_files,
                uploaded_files,
                merge_scope,
                max_files=max_files,
                max_extracted_bytes=max_extracted,
            )
            return self._rebuild_bundle_from_files_for_target(
                target=target,
                base_manifest=base_manifest,
                files=merged_files,
                uploaded_by_user_id=uploaded_by_user_id,
                explicit_subtask_points=subtask_points,
            )

        manifest = build_judgels_manifest(
            [entry.path for entry in entries],
            subtask_points=subtask_points,
            grading_type=target.grading_type,
        )
        bundle_bytes, sha256 = repack_bundle_with_manifest(archive_bytes, manifest)
        file_count = len({entry.path for entry in entries if entry.path != MANIFEST_FILENAME}) + 1
        return self._persist_bundle_for_target(
            target=target,
            bundle_bytes=bundle_bytes,
            sha256=sha256,
            manifest=manifest,
            file_count=file_count,
            uploaded_by_user_id=uploaded_by_user_id,
        )

    def _load_latest_spec_files(
        self,
        grading_spec_id: int,
        active_bundle_id: int | None,
    ) -> tuple[dict[str, bytes], dict[str, object]]:
        target = None
        if active_bundle_id is not None:
            target = self._bundle_repo.get_by_id(active_bundle_id)
        if target is None:
            existing = self._bundle_repo.list_for_spec(grading_spec_id)
            target = existing[0] if existing else None
        if target is None or not self._storage.exists(target.storage_path):
            return {}, {}
        with self._storage.open_bundle(target.storage_path) as stream:
            zip_bytes = stream.read()
        return read_zip_archive_files(zip_bytes), target.manifest_json

    def _require_spec_bundle_zip(
        self,
        grading_spec_id: int,
        bundle_id: int,
        *,
        bank_problem_id: int,
    ) -> tuple[BundleDTO, bytes]:
        bundle = self._bundle_repo.get_by_id(bundle_id)
        if bundle is None or bundle.grading_spec_id != grading_spec_id:
            raise ResourceNotFoundError(
                "Testcase bundle not found.",
                details={"bank_problem_id": bank_problem_id, "bundle_id": bundle_id},
            )
        if not self._storage.exists(bundle.storage_path):
            raise ResourceNotFoundError(
                "Testcase bundle archive not found.",
                details={"bank_problem_id": bank_problem_id, "bundle_id": bundle_id},
            )
        with self._storage.open_bundle(bundle.storage_path) as stream:
            zip_bytes = stream.read()
        return bundle, zip_bytes

    def _rebuild_bundle_from_files(
        self,
        *,
        problem: ProblemConfigDTO,
        base_manifest: dict[str, object],
        files: dict[str, bytes],
        uploaded_by_user_id: int,
        explicit_subtask_points: dict[int, float] | None = None,
    ) -> BundleDTO:
        return self._rebuild_bundle_from_files_for_target(
            target=_target_from_problem(problem),
            base_manifest=base_manifest,
            files=files,
            uploaded_by_user_id=uploaded_by_user_id,
            explicit_subtask_points=explicit_subtask_points,
        )

    def _rebuild_bundle_from_files_for_target(
        self,
        *,
        target: BundleGradingTargetDTO,
        base_manifest: dict[str, object],
        files: dict[str, bytes],
        uploaded_by_user_id: int,
        explicit_subtask_points: dict[int, float] | None = None,
    ) -> BundleDTO:
        entries = sorted(files.keys())
        subtask_points = (
            explicit_subtask_points
            if explicit_subtask_points is not None
            else resolve_applicable_subtask_points(base_manifest, entries)
        )
        draft_error: str | None = None
        try:
            manifest = build_judgels_manifest(
                entries,
                subtask_points=subtask_points,
                grading_type=target.grading_type,
                allow_incomplete_testcases=True,
            )
        except InvalidZipArchiveError as exc:
            draft_error = exc.message
            manifest = build_judgels_manifest(
                entries,
                subtask_points=None,
                grading_type=target.grading_type,
                allow_incomplete_testcases=True,
                allow_empty_official=True,
                require_grading_files=False,
            )
        bundle_bytes, sha256 = repack_files_with_manifest(files, manifest)
        return self._persist_bundle_for_target(
            target=target,
            bundle_bytes=bundle_bytes,
            sha256=sha256,
            manifest=manifest,
            file_count=len(files) + 1,
            uploaded_by_user_id=uploaded_by_user_id,
            draft_error=draft_error,
        )

    def _persist_bundle(
        self,
        *,
        problem: ProblemConfigDTO,
        bundle_bytes: bytes,
        sha256: str,
        manifest: dict[str, object],
        file_count: int,
        uploaded_by_user_id: int,
        draft_error: str | None = None,
        require_verification: bool = True,
    ) -> BundleDTO:
        return self._persist_bundle_for_target(
            target=_target_from_problem(problem),
            bundle_bytes=bundle_bytes,
            sha256=sha256,
            manifest=manifest,
            file_count=file_count,
            uploaded_by_user_id=uploaded_by_user_id,
            draft_error=draft_error,
            require_verification=require_verification,
        )

    def _persist_bundle_for_target(
        self,
        *,
        target: BundleGradingTargetDTO,
        bundle_bytes: bytes,
        sha256: str,
        manifest: dict[str, object],
        file_count: int,
        uploaded_by_user_id: int,
        draft_error: str | None = None,
        require_verification: bool = True,
    ) -> BundleDTO:
        existing = (
            self._bundle_repo.get_by_spec_and_sha256(target.grading_spec_id, sha256)
            if target.grading_spec_id > 0 and hasattr(self._bundle_repo, "get_by_spec_and_sha256")
            else self._bundle_repo.get_by_problem_and_sha256(target.problem_id, sha256)
        )
        if existing is not None:
            return replace(
                self._handle_existing_bundle_for_target(target, existing, bundle_bytes),
                problem_id=target.problem_id,
            )

        checker_language = extract_checker_language(manifest)
        communicator_language = extract_communicator_language(manifest)
        verify_language = communicator_language or checker_language
        if draft_error is not None:
            verification_status = BundleVerificationStatus.FAILED.value
        else:
            verification_status = (
                BundleVerificationStatus.VERIFYING.value
                if require_verification and verify_language is not None
                else BundleVerificationStatus.READY.value
            )
        storage_path = self._storage.save_bundle(target.storage_scope_id, sha256, bundle_bytes)
        record = CreateBundleRecordDTO(
            problem_id=target.problem_id,
            grading_spec_id=target.grading_spec_id,
            sha256=sha256,
            storage_path=storage_path,
            archive_size_bytes=len(bundle_bytes),
            file_count=file_count,
            manifest_json=manifest,
            checker_language=verify_language,
            verification_status=verification_status,
            verification_log=draft_error,
            uploaded_by_user_id=uploaded_by_user_id,
        )

        with transaction.atomic():
            created = self._bundle_repo.create_bundle(record)
            is_active = verification_status == BundleVerificationStatus.READY.value
            if is_active:
                self._activate_bundle_for_target(target, created.id)

        if draft_error is not None or not require_verification:
            return replace(created, is_active=is_active)
        if communicator_language is not None:
            self._enqueue_verify_program(
                created,
                build_verify_communicator_job_message(
                    job_id=str(uuid.uuid4()),
                    bundle_id=created.id,
                    problem=target,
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
                    problem=target,
                    bundle_sha256=created.sha256,
                    checker_language=checker_language,
                    enqueued_at_ms=utc_now_ms(),
                ),
                kind_label="VERIFY_CHECKER",
            )

        return replace(created, is_active=is_active)

    def _activate_bundle_for_target(
        self,
        target: BundleGradingTargetDTO,
        bundle_id: int,
    ) -> None:
        if target.problem_id > 0:
            self._problem_repo.set_active_bundle(target.problem_id, bundle_id)
        elif target.grading_spec_id > 0:
            self._problem_repo.set_active_bundle_for_spec(target.grading_spec_id, bundle_id)

    def _handle_existing_bundle_for_target(
        self,
        target: BundleGradingTargetDTO,
        existing: BundleDTO,
        bundle_bytes: bytes,
    ) -> BundleDTO:
        if not self._storage.exists(existing.storage_path):
            self._storage.save_bundle(target.storage_scope_id, existing.sha256, bundle_bytes)
        is_active = target.active_bundle_id == existing.id
        if existing.verification_status == BundleVerificationStatus.READY.value and not is_active:
            self._activate_bundle_for_target(target, existing.id)
            is_active = True
        return replace(existing, is_active=is_active)

    def list_bundle_files(self, problem_id: int, bundle_id: int) -> BundleFileListDTO:
        problem, bundle, zip_bytes = self._require_bundle_zip(problem_id, bundle_id)
        files = [
            BundleFileEntryDTO(
                path=path,
                size_bytes=size_bytes,
                category=classify_bundle_file(path),
            )
            for path, size_bytes in list_zip_file_entries(zip_bytes)
        ]
        return BundleFileListDTO(
            bundle_id=bundle.id,
            problem_id=problem.id,
            sha256=bundle.sha256,
            verification_status=bundle.verification_status,
            is_active=problem.active_bundle_id == bundle.id,
            files=files,
        )

    def get_bundle_file_content(
        self,
        problem_id: int,
        bundle_id: int,
        path: str,
    ) -> BundleFileContentDTO:
        _, _, zip_bytes = self._require_bundle_zip(problem_id, bundle_id)
        raw, full_size, is_truncated = read_zip_file(
            zip_bytes,
            path,
            max_bytes=MAX_BUNDLE_FILE_PREVIEW_BYTES,
        )
        encoding, content = encode_file_preview(raw, is_truncated=is_truncated)
        return BundleFileContentDTO(
            path=normalize_bundle_entry_path(path),
            size_bytes=full_size,
            preview_size_bytes=len(raw),
            is_truncated=is_truncated,
            encoding=encoding,
            content=content,
        )

    def download_bundle_file(
        self,
        problem_id: int,
        bundle_id: int,
        path: str,
    ) -> BundleFileDownloadDTO:
        _, _, zip_bytes = self._require_bundle_zip(problem_id, bundle_id)
        raw, _, _ = read_zip_file(zip_bytes, path)
        normalized_path = normalize_bundle_entry_path(path)
        filename = PurePosixPath(normalized_path).name or f"bundle-{bundle_id}-file"
        return BundleFileDownloadDTO(
            path=normalized_path,
            filename=filename,
            content=raw,
        )

    def get_bundle_stream(self, problem_id: int, sha256: str) -> BundleDownloadDTO:
        if not _SHA256_RE.match(sha256):
            raise InvalidPayloadError(
                "Bundle SHA-256 digest must be a 64-character hexadecimal string.",
                details={"sha256": sha256},
            )
        normalized_sha = sha256.lower()
        bundle: BundleDTO | None = None
        if problem_id == 0 and hasattr(self._bundle_repo, "get_by_sha256"):
            bundle = self._bundle_repo.get_by_sha256(normalized_sha)
        else:
            problem = self._problem_repo.get_by_id(problem_id)
            if (
                problem is not None
                and problem.effective_grading_spec_id > 0
                and hasattr(self._bundle_repo, "get_by_spec_and_sha256")
            ):
                bundle = self._bundle_repo.get_by_spec_and_sha256(
                    problem.effective_grading_spec_id,
                    normalized_sha,
                )
                if (
                    bundle is None
                    and problem.default_grading_spec_id > 0
                    and problem.default_grading_spec_id != problem.effective_grading_spec_id
                ):
                    bundle = self._bundle_repo.get_by_spec_and_sha256(
                        problem.default_grading_spec_id,
                        normalized_sha,
                    )
            if bundle is None:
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

    @staticmethod
    def _assert_bundle_writable(problem: ProblemConfigDTO) -> None:
        if problem.shared_placement_count > 1 and not problem.is_grading_overridden:
            raise ConflictError(
                "Test case bundle is shared with other units via the canonical bank problem. "
                "Activate a Grading Override for this unit before modifying test cases.",
                code="SHARED_PROBLEM_OVERRIDE_REQUIRED",
                details={
                    "bank_problem_id": problem.bank_problem_id,
                    "shared_placement_count": problem.shared_placement_count,
                },
            )

    def _require_bundle_zip(
        self,
        problem_id: int,
        bundle_id: int,
    ) -> tuple[ProblemConfigDTO, BundleDTO, bytes]:
        problem = self._require_problem(problem_id)
        bundle = self._bundle_repo.get_by_id(bundle_id)
        is_owner = False
        if bundle is not None:
            if problem.effective_grading_spec_id > 0 and bundle.grading_spec_id > 0:
                is_owner = bundle.grading_spec_id == problem.effective_grading_spec_id
            else:
                is_owner = bundle.problem_id == problem_id
        if bundle is None or not is_owner:
            raise ResourceNotFoundError(
                "Testcase bundle not found.",
                details={"problem_id": problem_id, "bundle_id": bundle_id},
            )
        if not self._storage.exists(bundle.storage_path):
            raise ResourceNotFoundError(
                "Testcase bundle archive not found.",
                details={"problem_id": problem_id, "bundle_id": bundle_id},
            )
        with self._storage.open_bundle(bundle.storage_path) as stream:
            zip_bytes = stream.read()
        return problem, bundle, zip_bytes

    def _clone_or_reuse_bundle(
        self,
        *,
        target_problem: ProblemConfigDTO,
        source_bundle: BundleDTO,
        actor_user_id: int,
    ) -> BundleDTO:
        existing = (
            self._bundle_repo.get_by_spec_and_sha256(
                target_problem.effective_grading_spec_id,
                source_bundle.sha256,
            )
            if target_problem.effective_grading_spec_id > 0
            and hasattr(self._bundle_repo, "get_by_spec_and_sha256")
            else self._bundle_repo.get_by_problem_and_sha256(
                target_problem.id,
                source_bundle.sha256,
            )
        )
        if existing is not None:
            return replace(existing, problem_id=target_problem.id)
        return self._bundle_repo.create_bundle(
            CreateBundleRecordDTO(
                problem_id=target_problem.id,
                grading_spec_id=target_problem.effective_grading_spec_id,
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
