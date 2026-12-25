from __future__ import annotations

from django.db import transaction

from reejudge.core.pagination import paginate_queryset
from reejudge.modules.problems.dtos.bank_problem_dto import (
    BankProblemDTO,
    BankProblemFilterDTO,
    BankProblemListItemDTO,
    BankProblemPageDTO,
    BankProblemPlacementSummaryDTO,
    CreateBankProblemDTO,
)
from reejudge.modules.problems.models.bank_problem_model import BankProblem
from reejudge.modules.problems.models.grading_spec_model import GradingSpec
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.problems.repositories.bank_problem_asset_repository import (
    BankProblemAssetRepository,
)
from reejudge.modules.problems.repositories.grading_spec_repository import grading_spec_to_dto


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
            BankProblem.objects.with_default_spec()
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
                "course_id", "chapter", "id"
            )
            placements = tuple(
                BankProblemPlacementSummaryDTO(
                    problem_id=row.id,
                    usage_key=row.usage_key,
                    course_id=row.course_id,
                    chapter=row.chapter,
                    title=row.title or row.slug,
                    is_grading_overridden=row.grading_spec_override_id is not None,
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
            default_grading_spec=grading_spec_to_dto(instance.default_grading_spec),
            forked_from_id=instance.forked_from_id,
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

    def create_bank_problem(
        self,
        dto: CreateBankProblemDTO,
        *,
        normalized_source: str,
        rendered_html: str,
        existing_grading_spec_id: int | None = None,
        forked_from_id: int | None = None,
    ) -> BankProblemDTO:
        with transaction.atomic():
            if existing_grading_spec_id is not None:
                spec_id = existing_grading_spec_id
            else:
                spec = GradingSpec.objects.create(
                    label="Default",
                    grading_type=dto.grading_type,
                    scoring_style=dto.scoring_style,
                    checker_type=dto.checker_type,
                    float_epsilon=dto.float_epsilon,
                    time_limit_ms=dto.time_limit_ms,
                    memory_limit_kb=dto.memory_limit_kb,
                    allowed_languages=list(dto.allowed_languages),
                    starter_code=dict(dto.starter_code),
                )
                spec_id = spec.id
            created = BankProblem.objects.create(
                slug=dto.slug,
                title=dto.title,
                statement_format=dto.statement_format,
                statement_source=normalized_source,
                statement_html=rendered_html,
                default_grading_spec_id=spec_id,
                forked_from_id=forked_from_id,
                owner_user_id=dto.owner_user_id,
                visibility=dto.visibility,
            )
        result = self.get_by_id(
            created.id,
            actor_user_id=dto.owner_user_id,
            is_global_staff=True,
            include_details=True,
        )
        assert result is not None
        return result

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
            setattr(instance, key, value)
            changed.append(key)
        changed.append("updated_at")
        instance.save(update_fields=changed)
        return True

    def count_placements(self, bank_problem_id: int) -> int:
        return int(ProblemConfig.objects.filter(bank_problem_id=bank_problem_id).count())

    def list_course_ids_using_bank_problem(self, bank_problem_id: int) -> list[str]:
        return list(
            ProblemConfig.objects.filter(bank_problem_id=bank_problem_id)
            .values_list("course_id", flat=True)
            .distinct()
        )

    def delete_bank_problem(self, bank_problem_id: int) -> bool:
        with transaction.atomic():
            instance = BankProblem.objects.filter(id=bank_problem_id).first()
            if instance is None:
                return False
            spec_id = instance.default_grading_spec_id
            instance.delete()
            GradingSpec.objects.filter(id=spec_id).delete()
        return True

    def search_bank(
        self,
        *,
        actor_user_id: int,
        is_global_staff: bool,
        staff_course_ids: set[str],
        filters: BankProblemFilterDTO,
    ) -> BankProblemPageDTO:
        base_qs = (
            BankProblem.objects.with_default_spec()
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
                grading_type=row.default_grading_spec.grading_type,
                scoring_style=row.default_grading_spec.scoring_style,
                time_limit_ms=row.default_grading_spec.time_limit_ms,
                memory_limit_kb=row.default_grading_spec.memory_limit_kb,
                has_active_bundle=row.default_grading_spec.active_bundle_id is not None,
                active_bundle_id=row.default_grading_spec.active_bundle_id,
                owner_user_id=row.owner_user_id,
                visibility=row.visibility,
                placement_count=int(getattr(row, "placement_count", 0)),
                forked_from_id=row.forked_from_id,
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
