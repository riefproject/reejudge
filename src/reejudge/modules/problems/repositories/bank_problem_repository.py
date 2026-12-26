from __future__ import annotations

from django.db import IntegrityError, transaction

from reejudge.core.errors.exceptions import ConflictError
from reejudge.core.pagination import paginate_queryset
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.problems.dtos.bank_problem_dto import (
    BankProblemDTO,
    BankProblemFilterDTO,
    BankProblemListItemDTO,
    BankProblemPageDTO,
    BankProblemPlacementSummaryDTO,
    CreateBankProblemDTO,
)
from reejudge.modules.problems.models.bank_problem_model import BankProblem
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.problems.repositories.bank_problem_asset_repository import (
    BankProblemAssetRepository,
)


def _can_edit_bank(bank: BankProblem, *, actor_user_id: int, is_global_staff: bool) -> bool:
    if is_global_staff:
        return True
    return bank.owner_user_id > 0 and bank.owner_user_id == actor_user_id


class BankProblemRepository:
    def __init__(
        self,
        asset_repo: BankProblemAssetRepository | None = None,
    ) -> None:
        self._asset_repo = asset_repo if asset_repo is not None else BankProblemAssetRepository()

    def get_by_id(
        self,
        bank_problem_id: int,
        *,
        actor_user_id: int = 0,
        is_global_staff: bool = False,
        include_details: bool = False,
    ) -> BankProblemDTO | None:
        instance = (
            BankProblem.objects.with_relations()
            .with_placement_counts()
            .filter(id=bank_problem_id)
            .first()
        )
        if instance is None:
            return None
        placements: tuple[BankProblemPlacementSummaryDTO, ...] = ()
        assets = ()
        if include_details:
            placement_rows = ProblemConfig.objects.filter(bank_problem_id=bank_problem_id).order_by(
                "course_id", "chapter", "subchapter", "id"
            )
            placements = tuple(
                BankProblemPlacementSummaryDTO(
                    problem_id=row.id,
                    usage_key=row.usage_key,
                    course_id=row.course_id,
                    chapter=row.chapter,
                    subchapter=row.subchapter,
                    title=row.title or row.slug,
                )
                for row in placement_rows
            )
            assets = tuple(self._asset_repo.list_for_bank_problem(bank_problem_id))
        return BankProblemDTO(
            id=instance.id,
            slug=instance.slug,
            title=instance.title,
            statement_format=instance.statement_format,
            statement_source=instance.statement_source,
            statement_html=instance.statement_html,
            active_bundle_id=instance.active_bundle_id,
            grading_type=instance.grading_type,
            scoring_style=instance.scoring_style,
            checker_type=instance.checker_type,
            float_epsilon=instance.float_epsilon,
            time_limit_ms=instance.time_limit_ms,
            memory_limit_kb=instance.memory_limit_kb,
            allowed_languages=tuple(instance.allowed_languages or ()),
            starter_code=dict(instance.starter_code or {}),
            forked_from_id=instance.forked_from_id,
            forked_from_title=instance.forked_from.title if instance.forked_from else None,
            owner_user_id=instance.owner_user_id,
            visibility=instance.visibility,
            placement_count=int(getattr(instance, "placement_count", 0)),
            created_at=instance.created_at,
            updated_at=instance.updated_at,
            placements=placements,
            assets=assets,
            can_edit=_can_edit_bank(
                instance,
                actor_user_id=actor_user_id,
                is_global_staff=is_global_staff,
            ),
        )

    def slug_exists(
        self,
        slug: str,
        *,
        exclude_bank_problem_id: int | None = None,
    ) -> bool:
        qs = BankProblem.objects.filter(slug__iexact=slug.strip())
        if exclude_bank_problem_id is not None:
            qs = qs.exclude(id=exclude_bank_problem_id)
        return qs.exists()

    def allocate_unique_slug(
        self,
        base_slug: str,
        *,
        exclude_bank_problem_id: int | None = None,
    ) -> str:
        return BankProblem.objects.allocate_unique_slug(
            base_slug,
            exclude_id=exclude_bank_problem_id,
        )

    def create_bank_problem(
        self,
        dto: CreateBankProblemDTO,
        *,
        normalized_source: str,
        rendered_html: str,
        forked_from_id: int | None = None,
    ) -> BankProblemDTO:
        try:
            with transaction.atomic():
                created = BankProblem.objects.create(
                    slug=dto.slug,
                    title=dto.title,
                    statement_format=dto.statement_format,
                    statement_source=normalized_source,
                    statement_html=rendered_html,
                    grading_type=dto.grading_type,
                    scoring_style=dto.scoring_style,
                    checker_type=dto.checker_type,
                    float_epsilon=dto.float_epsilon,
                    time_limit_ms=dto.time_limit_ms,
                    memory_limit_kb=dto.memory_limit_kb,
                    allowed_languages=list(dto.allowed_languages),
                    starter_code=dict(dto.starter_code),
                    forked_from_id=forked_from_id,
                    owner_user_id=dto.owner_user_id,
                    visibility=dto.visibility,
                )
        except IntegrityError as exc:
            raise ConflictError(
                "Slug is already taken.",
                code="SLUG_ALREADY_EXISTS",
                details={"field": "slug", "slug": dto.slug},
            ) from exc
        result = self.get_by_id(
            created.id,
            actor_user_id=dto.owner_user_id,
            is_global_staff=True,
            include_details=True,
        )
        assert result is not None
        return result

    def clone_active_bundle(
        self,
        *,
        source_bank_problem_id: int,
        target_bank_problem_id: int,
        actor_user_id: int = 0,
    ) -> int | None:
        source = (
            BankProblem.objects.select_related("active_bundle")
            .filter(id=source_bank_problem_id)
            .first()
        )
        if source is None or source.active_bundle is None:
            return None
        src_bundle = source.active_bundle
        with transaction.atomic():
            cloned_bundle = TestcaseBundle.objects.create(
                bank_problem_id=target_bank_problem_id,
                sha256=src_bundle.sha256,
                storage_path=src_bundle.storage_path,
                archive_size_bytes=src_bundle.archive_size_bytes,
                file_count=src_bundle.file_count,
                manifest_json=dict(src_bundle.manifest_json),
                checker_language=src_bundle.checker_language,
                verification_status=src_bundle.verification_status,
                verification_log=src_bundle.verification_log,
                uploaded_by_user_id=actor_user_id or src_bundle.uploaded_by_user_id,
            )
            BankProblem.objects.filter(id=target_bank_problem_id).update(
                active_bundle_id=cloned_bundle.id
            )
        return int(cloned_bundle.id)

    def update_fields(
        self,
        bank_problem_id: int,
        updates: dict[str, object],
    ) -> bool:
        if not updates:
            return BankProblem.objects.filter(id=bank_problem_id).exists()
        instance = BankProblem.objects.filter(id=bank_problem_id).first()
        if instance is None:
            return False
        changed: list[str] = []
        for key, value in updates.items():
            if key == "allowed_languages" and isinstance(value, tuple):
                value = list(value)
            elif key == "starter_code" and isinstance(value, dict):
                value = dict(value)
            setattr(instance, key, value)
            changed.append(key)
        changed.append("updated_at")
        try:
            with transaction.atomic():
                instance.save(update_fields=changed)
                if "slug" in updates and isinstance(updates["slug"], str):
                    ProblemConfig.objects.filter(bank_problem_id=bank_problem_id).update(
                        slug=updates["slug"]
                    )
        except IntegrityError as exc:
            raise ConflictError(
                "Slug is already taken.",
                code="SLUG_ALREADY_EXISTS",
                details={"field": "slug", "slug": str(updates.get("slug", ""))},
            ) from exc
        return True

    def set_active_bundle(self, bank_problem_id: int, bundle_id: int | None) -> None:
        BankProblem.objects.filter(id=bank_problem_id).update(active_bundle_id=bundle_id)

    def count_placements(self, bank_problem_id: int) -> int:
        return int(ProblemConfig.objects.filter(bank_problem_id=bank_problem_id).count())

    def list_course_ids_using_bank_problem(self, bank_problem_id: int) -> list[str]:
        return list(
            ProblemConfig.objects.filter(bank_problem_id=bank_problem_id)
            .values_list("course_id", flat=True)
            .distinct()
        )

    def delete_bank_problem(self, bank_problem_id: int) -> bool:
        deleted_count, _ = BankProblem.objects.filter(id=bank_problem_id).delete()
        return deleted_count > 0

    def search_bank(
        self,
        *,
        actor_user_id: int,
        is_global_staff: bool,
        staff_course_ids: set[str],
        filters: BankProblemFilterDTO,
    ) -> BankProblemPageDTO:
        base_qs = (
            BankProblem.objects.with_relations()
            .with_placement_counts()
            .visible_to_staff(
                user_id=actor_user_id,
                is_global_staff=is_global_staff,
                staff_course_ids=staff_course_ids,
            )
            .filter_bank(
                search=filters.search,
                visibility=filters.visibility,
                grading_type=filters.grading_type,
                owner_user_id=actor_user_id if filters.owner_only else None,
                has_active_bundle=filters.has_active_bundle,
            )
        )
        if filters.page_request is not None:
            total_count, rows = paginate_queryset(base_qs, filters.page_request)
        else:
            total_count = int(base_qs.count())
            rows = list(base_qs.order_by("-updated_at", "-id")[:20])

        items = tuple(
            BankProblemListItemDTO(
                id=row.id,
                slug=row.slug,
                title=row.title,
                statement_format=row.statement_format,
                grading_type=row.grading_type,
                scoring_style=row.scoring_style,
                time_limit_ms=row.time_limit_ms,
                memory_limit_kb=row.memory_limit_kb,
                has_active_bundle=row.active_bundle_id is not None,
                active_bundle_id=row.active_bundle_id,
                owner_user_id=row.owner_user_id,
                visibility=row.visibility,
                placement_count=int(getattr(row, "placement_count", 0)),
                forked_from_id=row.forked_from_id,
                forked_from_title=row.forked_from.title if row.forked_from else None,
                can_edit=_can_edit_bank(
                    row,
                    actor_user_id=actor_user_id,
                    is_global_staff=is_global_staff,
                ),
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        )
        return BankProblemPageDTO(total_count=total_count, results=items)
