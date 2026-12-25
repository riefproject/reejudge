from __future__ import annotations

from typing import Protocol

from reejudge.modules.bundles.dtos.bundle_dto import BundleDTO, CreateBundleRecordDTO


class TestcaseBundleRepositoryPort(Protocol):
    def get_by_id(self, bundle_id: int) -> BundleDTO | None: ...

    def get_by_spec_and_sha256(self, grading_spec_id: int, sha256: str) -> BundleDTO | None: ...

    def get_by_problem_and_sha256(self, problem_id: int, sha256: str) -> BundleDTO | None: ...

    def get_by_sha256(self, sha256: str) -> BundleDTO | None: ...

    def create_bundle(self, dto: CreateBundleRecordDTO) -> BundleDTO: ...

    def list_for_spec(self, grading_spec_id: int) -> list[BundleDTO]: ...

    def list_for_problem(self, problem_id: int) -> list[BundleDTO]: ...

    def update_verification_status(
        self,
        bundle_id: int,
        *,
        status: str,
        verification_log: str | None = None,
    ) -> BundleDTO | None: ...
