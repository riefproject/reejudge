from __future__ import annotations

import re
from dataclasses import replace

from django.conf import settings
from django.db import transaction

from reejudge.core.constants import (
    DEFAULT_MAX_ZIP_ARCHIVE_BYTES,
    DEFAULT_MAX_ZIP_EXTRACTED_BYTES,
    DEFAULT_MAX_ZIP_FILES,
)
from reejudge.core.enums import BundleVerificationStatus
from reejudge.core.errors.exceptions import InvalidPayloadError, ResourceNotFoundError
from reejudge.core.interfaces.storage_interface import BundleStoragePort
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos.bundle_dto import (
    BundleDownloadDTO,
    BundleDTO,
    CreateBundleRecordDTO,
    UploadBundleInputDTO,
)
from reejudge.modules.bundles.helpers.judgels_manifest_helper import (
    MANIFEST_FILENAME,
    build_judgels_manifest,
    extract_checker_language,
    repack_bundle_with_manifest,
)
from reejudge.modules.bundles.helpers.zip_security_helper import validate_zip_archive
from reejudge.modules.bundles.interfaces.bundle_repository_interface import (
    TestcaseBundleRepositoryPort,
)
from reejudge.modules.bundles.repositories.testcase_bundle_repository import (
    TestcaseBundleRepository,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class BundleService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        bundle_repo: TestcaseBundleRepositoryPort | None = None,
        storage: BundleStoragePort | None = None,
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

    def upload_bundle(self, dto: UploadBundleInputDTO) -> BundleDTO:
        problem = self._problem_repo.get_by_id(dto.problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": dto.problem_id},
            )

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
        )
        bundle_bytes, sha256 = repack_bundle_with_manifest(dto.archive_bytes, manifest)

        existing = self._bundle_repo.get_by_problem_and_sha256(dto.problem_id, sha256)
        if existing is not None:
            if not self._storage.exists(existing.storage_path):
                self._storage.save_bundle(dto.problem_id, sha256, bundle_bytes)
            is_active = problem.active_bundle_id == existing.id
            if (
                existing.verification_status == BundleVerificationStatus.READY.value
                and not is_active
            ):
                self._problem_repo.set_active_bundle(dto.problem_id, existing.id)
                is_active = True
            return replace(existing, is_active=is_active)

        checker_language = extract_checker_language(manifest)
        verification_status = (
            BundleVerificationStatus.VERIFYING.value
            if checker_language is not None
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
            checker_language=checker_language,
            verification_status=verification_status,
            uploaded_by_user_id=dto.uploaded_by_user_id,
        )

        with transaction.atomic():
            created = self._bundle_repo.create_bundle(record)
            is_active = verification_status == BundleVerificationStatus.READY.value
            if is_active:
                self._problem_repo.set_active_bundle(dto.problem_id, created.id)

        return replace(created, is_active=is_active)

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
