from __future__ import annotations

import uuid

from django.conf import settings

from reejudge.core.constants import DEFAULT_MAX_STATEMENT_ASSET_BYTES
from reejudge.core.errors.exceptions import PermissionDeniedError, ResourceNotFoundError
from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import CourseAccessPort, UserLike
from reejudge.core.interfaces.storage_interface import StatementAssetStoragePort
from reejudge.core.storage_adapter import DjangoStatementAssetStorageAdapter
from reejudge.modules.problems.dtos.bank_problem_dto import (
    BankProblemAssetDownloadDTO,
    BankProblemAssetDTO,
)
from reejudge.modules.problems.helpers.statement_render_helper import (
    normalize_and_validate_statement_asset,
)
from reejudge.modules.problems.repositories.bank_problem_asset_repository import (
    BankProblemAssetRepository,
)
from reejudge.modules.problems.repositories.bank_problem_repository import BankProblemRepository
from reejudge.modules.problems.services.bank_problem_service import BankProblemService


class BankProblemAssetService:
    def __init__(
        self,
        bank_service: BankProblemService | None = None,
        bank_repo: BankProblemRepository | None = None,
        asset_repo: BankProblemAssetRepository | None = None,
        storage: StatementAssetStoragePort | None = None,
        access_port: CourseAccessPort | None = None,
    ) -> None:
        self._bank_repo = bank_repo if bank_repo is not None else BankProblemRepository()
        self._asset_repo = asset_repo if asset_repo is not None else BankProblemAssetRepository()
        self._storage: StatementAssetStoragePort = (
            storage if storage is not None else DjangoStatementAssetStorageAdapter()
        )
        self._access_port: CourseAccessPort = (
            access_port if access_port is not None else get_course_access_adapter()
        )
        self._bank_service = (
            bank_service
            if bank_service is not None
            else BankProblemService(
                bank_repo=self._bank_repo,
                asset_repo=self._asset_repo,
                access_port=self._access_port,
            )
        )

    def list_assets(self, user: UserLike, bank_problem_id: int) -> list[BankProblemAssetDTO]:
        self._bank_service.get_bank_problem(user, bank_problem_id)
        return self._asset_repo.list_for_bank_problem(bank_problem_id)

    def upload_asset(
        self,
        user: UserLike,
        bank_problem_id: int,
        *,
        filename: str,
        raw_bytes: bytes,
    ) -> BankProblemAssetDTO:
        bank = self._bank_service.get_bank_problem(user, bank_problem_id)
        if not bank.can_edit:
            raise PermissionDeniedError(
                "Only the bank problem owner or global staff may upload statement assets.",
                details={"bank_problem_id": bank_problem_id},
            )
        max_bytes = int(
            getattr(
                settings, "REEJUDGE_MAX_STATEMENT_ASSET_BYTES", DEFAULT_MAX_STATEMENT_ASSET_BYTES
            )
        )
        normalized_filename, content_type = normalize_and_validate_statement_asset(
            filename,
            raw_bytes,
            max_bytes=max_bytes,
        )
        storage_filename = f"{uuid.uuid4().hex[:12]}_{normalized_filename}"
        storage_path = self._storage.save_asset(bank_problem_id, storage_filename, raw_bytes)
        return self._asset_repo.upsert_asset(
            bank_problem_id=bank_problem_id,
            filename=normalized_filename,
            content_type=content_type,
            size_bytes=len(raw_bytes),
            storage_path=storage_path,
            uploaded_by_user_id=int(user.id or 0),
        )

    def delete_asset(self, user: UserLike, bank_problem_id: int, asset_id: int) -> None:
        bank = self._bank_service.get_bank_problem(user, bank_problem_id)
        if not bank.can_edit:
            raise PermissionDeniedError(
                "Only the bank problem owner or global staff may delete statement assets.",
                details={"bank_problem_id": bank_problem_id},
            )
        found = self._asset_repo.get_by_id(asset_id)
        if found is None or found[0].bank_problem_id != bank_problem_id:
            raise ResourceNotFoundError(
                "Statement asset not found.",
                details={"bank_problem_id": bank_problem_id, "asset_id": asset_id},
            )
        deleted = self._asset_repo.delete_asset(asset_id)
        if deleted is not None:
            storage_path, still_referenced = deleted
            if not still_referenced:
                self._storage.delete_asset(storage_path)

    def download_asset(
        self,
        user: UserLike,
        bank_problem_id: int,
        filename: str,
    ) -> BankProblemAssetDownloadDTO:
        if not user.is_authenticated:
            raise PermissionDeniedError("Authentication is required to view statement assets.")

        bank = self._bank_repo.get_by_id(
            bank_problem_id,
            actor_user_id=int(user.id or 0),
            is_global_staff=bool(user.is_staff or user.is_superuser),
            include_details=False,
        )
        if bank is None:
            raise ResourceNotFoundError(
                "Statement asset not found.",
                details={"bank_problem_id": bank_problem_id, "filename": filename},
            )

        is_allowed = bank.can_edit
        if not is_allowed:
            courses = self._bank_repo.list_course_ids_using_bank_problem(bank_problem_id)
            is_allowed = any(self._access_port.is_enrolled(user, cid) for cid in courses)
        if not is_allowed:
            try:
                self._bank_service.get_bank_problem(user, bank_problem_id)
                is_allowed = True
            except PermissionDeniedError:
                is_allowed = False

        if not is_allowed:
            raise PermissionDeniedError(
                "You do not have permission to access this statement asset.",
                details={"bank_problem_id": bank_problem_id},
            )

        found = self._asset_repo.get_by_bank_and_filename(bank_problem_id, filename)
        if found is None:
            raise ResourceNotFoundError(
                "Statement asset not found.",
                details={"bank_problem_id": bank_problem_id, "filename": filename},
            )
        asset_dto, storage_path = found
        if not self._storage.exists(storage_path):
            raise ResourceNotFoundError(
                "Statement asset file not found in storage.",
                details={"bank_problem_id": bank_problem_id, "filename": filename},
            )
        return BankProblemAssetDownloadDTO(
            filename=asset_dto.filename,
            content_type=asset_dto.content_type,
            size_bytes=asset_dto.size_bytes,
            stream=self._storage.open_asset(storage_path),
        )
