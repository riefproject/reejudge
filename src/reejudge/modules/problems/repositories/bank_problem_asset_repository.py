from __future__ import annotations

from reejudge.core.constants import API_V1_PREFIX
from reejudge.modules.problems.dtos.bank_problem_dto import BankProblemAssetDTO
from reejudge.modules.problems.models.bank_problem_asset_model import BankProblemAsset


def build_asset_url(bank_problem_id: int, filename: str) -> str:
    return f"/{API_V1_PREFIX}bank-problems/{bank_problem_id}/assets/{filename}/"


def bank_asset_to_dto(instance: BankProblemAsset) -> BankProblemAssetDTO:
    return BankProblemAssetDTO(
        id=instance.id,
        bank_problem_id=instance.bank_problem_id,
        filename=instance.filename,
        content_type=instance.content_type,
        size_bytes=instance.size_bytes,
        url=build_asset_url(instance.bank_problem_id, instance.filename),
        uploaded_by_user_id=instance.uploaded_by_user_id,
        created_at=instance.created_at,
    )


class BankProblemAssetRepository:
    def list_for_bank_problem(self, bank_problem_id: int) -> list[BankProblemAssetDTO]:
        rows = BankProblemAsset.objects.filter(bank_problem_id=bank_problem_id).order_by(
            "created_at", "id"
        )
        return [bank_asset_to_dto(row) for row in rows]

    def get_by_id(self, asset_id: int) -> tuple[BankProblemAssetDTO, str] | None:
        row = BankProblemAsset.objects.filter(id=asset_id).first()
        if row is None:
            return None
        return bank_asset_to_dto(row), row.storage_path

    def get_by_bank_and_filename(
        self,
        bank_problem_id: int,
        filename: str,
    ) -> tuple[BankProblemAssetDTO, str] | None:
        row = BankProblemAsset.objects.filter(
            bank_problem_id=bank_problem_id,
            filename=filename,
        ).first()
        if row is None:
            return None
        return bank_asset_to_dto(row), row.storage_path

    def upsert_asset(
        self,
        *,
        bank_problem_id: int,
        filename: str,
        content_type: str,
        size_bytes: int,
        storage_path: str,
        uploaded_by_user_id: int,
    ) -> BankProblemAssetDTO:
        row, _ = BankProblemAsset.objects.update_or_create(
            bank_problem_id=bank_problem_id,
            filename=filename,
            defaults={
                "content_type": content_type,
                "size_bytes": size_bytes,
                "storage_path": storage_path,
                "uploaded_by_user_id": uploaded_by_user_id,
            },
        )
        return bank_asset_to_dto(row)

    def delete_asset(self, asset_id: int) -> tuple[str, bool] | None:
        row = BankProblemAsset.objects.filter(id=asset_id).first()
        if row is None:
            return None
        storage_path = row.storage_path
        row.delete()
        still_referenced = BankProblemAsset.objects.filter(storage_path=storage_path).exists()
        return storage_path, still_referenced

    def clone_assets_to_bank_problem(
        self,
        *,
        source_bank_problem_id: int,
        target_bank_problem_id: int,
        actor_user_id: int,
    ) -> list[BankProblemAssetDTO]:
        source_rows = list(
            BankProblemAsset.objects.filter(bank_problem_id=source_bank_problem_id).order_by("id")
        )
        created: list[BankProblemAssetDTO] = []
        for row in source_rows:
            cloned = BankProblemAsset.objects.create(
                bank_problem_id=target_bank_problem_id,
                filename=row.filename,
                content_type=row.content_type,
                size_bytes=row.size_bytes,
                storage_path=row.storage_path,
                uploaded_by_user_id=actor_user_id or row.uploaded_by_user_id,
            )
            created.append(bank_asset_to_dto(cloned))
        return created
