from __future__ import annotations

from reejudge.modules.bundles.dtos.bundle_dto import BundleDTO, CreateBundleRecordDTO
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle


def _to_dto(instance: TestcaseBundle, *, problem_id: int = 0) -> BundleDTO:
    return BundleDTO(
        id=instance.id,
        problem_id=problem_id,
        bank_problem_id=instance.bank_problem_id,
        sha256=instance.sha256,
        storage_path=instance.storage_path,
        archive_size_bytes=instance.archive_size_bytes,
        file_count=instance.file_count,
        manifest_json=dict(instance.manifest_json),
        checker_language=instance.checker_language,
        verification_status=instance.verification_status,
        verification_log=instance.verification_log,
        uploaded_by_user_id=instance.uploaded_by_user_id,
        created_at=instance.created_at,
    )


class TestcaseBundleRepository:
    def get_by_id(self, bundle_id: int) -> BundleDTO | None:
        instance = TestcaseBundle.objects.filter(id=bundle_id).first()
        return _to_dto(instance) if instance is not None else None

    def get_by_bank_and_sha256(self, bank_problem_id: int, sha256: str) -> BundleDTO | None:
        instance = TestcaseBundle.objects.by_bank_problem_and_sha256(
            bank_problem_id,
            sha256,
        ).first()
        return _to_dto(instance) if instance is not None else None

    def get_by_problem_and_sha256(self, problem_id: int, sha256: str) -> BundleDTO | None:
        instance = TestcaseBundle.objects.by_problem_and_sha256(problem_id, sha256).first()
        return _to_dto(instance, problem_id=problem_id) if instance is not None else None

    def get_by_sha256(self, sha256: str) -> BundleDTO | None:
        instance = TestcaseBundle.objects.filter(sha256=sha256.lower()).order_by("-id").first()
        return _to_dto(instance) if instance is not None else None

    def create_bundle(self, dto: CreateBundleRecordDTO) -> BundleDTO:
        if dto.bank_problem_id > 0:
            instance = TestcaseBundle.objects.create(
                bank_problem_id=dto.bank_problem_id,
                sha256=dto.sha256.lower(),
                storage_path=dto.storage_path,
                archive_size_bytes=dto.archive_size_bytes,
                file_count=dto.file_count,
                manifest_json=dto.manifest_json,
                checker_language=dto.checker_language,
                verification_status=dto.verification_status,
                verification_log=dto.verification_log,
                uploaded_by_user_id=dto.uploaded_by_user_id,
            )
        else:
            instance = TestcaseBundle.objects.create(
                problem_id=dto.problem_id,
                sha256=dto.sha256.lower(),
                storage_path=dto.storage_path,
                archive_size_bytes=dto.archive_size_bytes,
                file_count=dto.file_count,
                manifest_json=dto.manifest_json,
                checker_language=dto.checker_language,
                verification_status=dto.verification_status,
                verification_log=dto.verification_log,
                uploaded_by_user_id=dto.uploaded_by_user_id,
            )
        return _to_dto(instance, problem_id=dto.problem_id)

    def list_for_bank(self, bank_problem_id: int) -> list[BundleDTO]:
        queryset = TestcaseBundle.objects.for_bank_problem(bank_problem_id).order_by(
            "-created_at", "-id"
        )
        return [_to_dto(item) for item in queryset]

    def list_for_problem(self, problem_id: int) -> list[BundleDTO]:
        queryset = TestcaseBundle.objects.for_problem(problem_id).order_by("-created_at", "-id")
        return [_to_dto(item, problem_id=problem_id) for item in queryset]

    def update_verification_status(
        self,
        bundle_id: int,
        *,
        status: str,
        verification_log: str | None = None,
    ) -> BundleDTO | None:
        instance = TestcaseBundle.objects.filter(id=bundle_id).first()
        if instance is None:
            return None
        instance.verification_status = status
        instance.verification_log = verification_log
        instance.save(update_fields=["verification_status", "verification_log"])
        return _to_dto(instance)
