from __future__ import annotations

import logging
from dataclasses import replace

from django.conf import settings
from django.db import transaction

from reejudge.core.constants import DEFAULT_MAX_SOURCE_BYTES
from reejudge.core.enums import BankProblemVisibility, CheckerType
from reejudge.core.errors.exceptions import (
    ConflictError,
    InvalidPayloadError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from reejudge.core.interfaces.access_interface import (
    CourseAccessPort,
    OpenEdxOrDjangoAccessAdapter,
    UserLike,
)
from reejudge.core.types import is_set
from reejudge.modules.problems.dtos.bank_problem_dto import (
    BankProblemDTO,
    BankProblemFilterDTO,
    BankProblemPageDTO,
    CreateBankProblemDTO,
    UpdateBankProblemDTO,
    UpdateGradingSpecDTO,
)
from reejudge.modules.problems.dtos.problem_config_dto import (
    AutoPopulatePlanDTO,
    ProblemConfigDTO,
    ProblemGradingPlanDTO,
)
from reejudge.modules.problems.helpers.config_validation_helper import (
    validate_grading_spec_values,
)
from reejudge.modules.problems.helpers.starter_code_helper import (
    validate_and_normalize_starter_code,
)
from reejudge.modules.problems.helpers.statement_render_helper import (
    render_statement,
    rewrite_statement_asset_urls,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.interfaces.manifest_port import ProblemBundleManifestPort
from reejudge.modules.problems.repositories.bank_problem_asset_repository import (
    BankProblemAssetRepository,
)
from reejudge.modules.problems.repositories.bank_problem_repository import BankProblemRepository
from reejudge.modules.problems.repositories.grading_spec_repository import GradingSpecRepository
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)

logger = logging.getLogger(__name__)


def _is_global_staff(user: UserLike) -> bool:
    return bool(user.is_staff or user.is_superuser)


def _attach_bank_grading_plan(
    bank: BankProblemDTO,
    plan: ProblemGradingPlanDTO,
    *,
    active_bundle_id: int | None = None,
) -> BankProblemDTO:
    next_spec = (
        replace(bank.default_grading_spec, active_bundle_id=active_bundle_id)
        if active_bundle_id is not None
        else bank.default_grading_spec
    )
    return replace(
        bank,
        default_grading_spec=next_spec,
        test_data=plan.test_data,
        subtask_points=plan.subtask_points,
        custom_scorer_file=plan.custom_scorer_file,
        communicator_file=plan.communicator_file,
    )


class BankProblemService:
    def __init__(
        self,
        bank_repo: BankProblemRepository | None = None,
        spec_repo: GradingSpecRepository | None = None,
        asset_repo: BankProblemAssetRepository | None = None,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        access_port: CourseAccessPort | None = None,
        manifest_port: ProblemBundleManifestPort | None = None,
    ) -> None:
        self._bank_repo = bank_repo if bank_repo is not None else BankProblemRepository()
        self._spec_repo = spec_repo if spec_repo is not None else GradingSpecRepository()
        self._asset_repo = asset_repo if asset_repo is not None else BankProblemAssetRepository()
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._access_port: CourseAccessPort = (
            access_port if access_port is not None else OpenEdxOrDjangoAccessAdapter()
        )
        self._manifest_port = manifest_port

    def _resolve_staff_courses(self, user: UserLike) -> set[str]:
        if _is_global_staff(user):
            return set(self._problem_repo.list_distinct_course_ids())
        return {
            cid
            for cid in self._problem_repo.list_distinct_course_ids()
            if self._access_port.is_course_staff(user, cid)
        }

    def _require_any_staff(self, user: UserLike) -> set[str]:
        if not user.is_authenticated:
            raise PermissionDeniedError("Authentication is required.")
        if _is_global_staff(user):
            return self._resolve_staff_courses(user)
        staff_courses = self._resolve_staff_courses(user)
        if not staff_courses:
            raise PermissionDeniedError(
                "Course staff permission in at least one course is required."
            )
        return staff_courses

    def _can_read_bank(self, user: UserLike, bank: BankProblemDTO) -> bool:
        if _is_global_staff(user):
            return True
        actor_id = int(user.id or 0)
        if bank.owner_user_id > 0 and bank.owner_user_id == actor_id:
            return True
        staff_courses = self._resolve_staff_courses(user)
        if not staff_courses:
            return False
        if bank.visibility == BankProblemVisibility.SHARED_STAFF.value:
            return True
        using_courses = set(self._bank_repo.list_course_ids_using_bank_problem(bank.id))
        return bool(staff_courses & using_courses)

    def _can_edit_bank(self, user: UserLike, bank: BankProblemDTO) -> bool:
        if _is_global_staff(user):
            return True
        actor_id = int(user.id or 0)
        return bank.owner_user_id > 0 and bank.owner_user_id == actor_id

    def list_bank_problems(
        self,
        user: UserLike,
        filters: BankProblemFilterDTO,
    ) -> BankProblemPageDTO:
        staff_courses = self._require_any_staff(user)
        return self._bank_repo.search_bank(
            actor_user_id=int(user.id or 0),
            is_global_staff=_is_global_staff(user),
            staff_course_ids=staff_courses,
            filters=filters,
        )

    def create_bank_problem(
        self,
        user: UserLike,
        dto: CreateBankProblemDTO,
    ) -> BankProblemDTO:
        self._require_any_staff(user)
        slug = dto.slug.strip()
        title = dto.title.strip() or slug
        if not slug:
            raise InvalidPayloadError("slug must not be empty.", details={"field": "slug"})
        if dto.visibility not in {v.value for v in BankProblemVisibility}:
            raise InvalidPayloadError(
                "Invalid visibility value.",
                details={
                    "field": "visibility",
                    "allowed": [v.value for v in BankProblemVisibility],
                },
            )
        max_source_bytes = int(
            getattr(settings, "REEJUDGE_MAX_SOURCE_BYTES", DEFAULT_MAX_SOURCE_BYTES)
        )
        normalized_starter = validate_and_normalize_starter_code(
            dto.starter_code,
            max_source_bytes=max_source_bytes,
        )
        validate_grading_spec_values(
            grading_type=dto.grading_type,
            scoring_style=dto.scoring_style,
            checker_type=dto.checker_type,
            effective_checker_type=dto.checker_type,
            float_epsilon=dto.float_epsilon,
            has_float_epsilon=True,
            effective_float_epsilon=dto.float_epsilon,
            time_limit_ms=dto.time_limit_ms,
            memory_limit_kb=dto.memory_limit_kb,
            allowed_languages=dto.allowed_languages,
            starter_code=normalized_starter,
            max_source_bytes=max_source_bytes,
        )
        normalized_source, rendered_html = render_statement(
            dto.statement_format,
            dto.statement_source,
        )
        clean_dto = CreateBankProblemDTO(
            slug=slug,
            title=title,
            owner_user_id=int(user.id or dto.owner_user_id or 0),
            statement_format=dto.statement_format.strip().upper(),
            statement_source=normalized_source,
            visibility=dto.visibility,
            grading_type=dto.grading_type,
            scoring_style=dto.scoring_style,
            checker_type=dto.checker_type,
            float_epsilon=dto.float_epsilon,
            time_limit_ms=dto.time_limit_ms,
            memory_limit_kb=dto.memory_limit_kb,
            allowed_languages=dto.allowed_languages,
            starter_code=normalized_starter,
        )
        return self._bank_repo.create_bank_problem(
            clean_dto,
            normalized_source=normalized_source,
            rendered_html=rendered_html,
        )

    def require_readable_bank_problem(
        self,
        user: UserLike,
        bank_problem_id: int,
        *,
        include_details: bool = False,
    ) -> BankProblemDTO:
        bank = self._bank_repo.get_by_id(
            bank_problem_id,
            actor_user_id=int(user.id or 0),
            is_global_staff=_is_global_staff(user),
            include_details=include_details,
        )
        if bank is None:
            raise ResourceNotFoundError(
                "Bank problem not found.",
                details={"bank_problem_id": bank_problem_id},
            )
        if not self._can_read_bank(user, bank):
            raise PermissionDeniedError(
                "You do not have permission to view this bank problem.",
                details={"bank_problem_id": bank_problem_id},
            )
        return bank

    def require_editable_bank_problem(
        self,
        user: UserLike,
        bank_problem_id: int,
    ) -> BankProblemDTO:
        bank = self._bank_repo.get_by_id(
            bank_problem_id,
            actor_user_id=int(user.id or 0),
            is_global_staff=_is_global_staff(user),
            include_details=False,
        )
        if bank is None:
            raise ResourceNotFoundError(
                "Bank problem not found.",
                details={"bank_problem_id": bank_problem_id},
            )
        if not self._can_edit_bank(user, bank):
            raise PermissionDeniedError(
                "Only the bank problem owner or global staff may edit this canonical problem. "
                "Use Grading Override or Fork on your course unit instead.",
                details={"bank_problem_id": bank_problem_id},
            )
        return bank

    def get_bank_problem(self, user: UserLike, bank_problem_id: int) -> BankProblemDTO:
        bank = self.require_readable_bank_problem(user, bank_problem_id, include_details=True)
        if self._manifest_port is not None:
            plan = self._manifest_port.get_grading_plan_for_spec(bank.default_grading_spec)
            bank = _attach_bank_grading_plan(bank, plan)
        return bank

    def auto_populate_bank_grading_plan(
        self,
        user: UserLike,
        bank_problem_id: int,
        *,
        grading_type: str | None = None,
        scoring_style: str | None = None,
    ) -> AutoPopulatePlanDTO:
        bank = self.require_readable_bank_problem(user, bank_problem_id, include_details=False)
        if self._manifest_port is None:
            return AutoPopulatePlanDTO()
        return self._manifest_port.auto_populate_plan_for_spec(
            bank.default_grading_spec,
            grading_type=grading_type,
            scoring_style=scoring_style,
        )

    def update_bank_problem(
        self,
        user: UserLike,
        bank_problem_id: int,
        dto: UpdateBankProblemDTO,
    ) -> BankProblemDTO:
        current = self.require_editable_bank_problem(user, bank_problem_id)

        updates: dict[str, object] = {}
        if is_set(dto.slug):
            cleaned_slug = dto.slug.strip()
            if not cleaned_slug:
                raise InvalidPayloadError("slug must not be empty.", details={"field": "slug"})
            updates["slug"] = cleaned_slug
        if is_set(dto.title):
            cleaned_title = dto.title.strip()
            if not cleaned_title:
                raise InvalidPayloadError("title must not be empty.", details={"field": "title"})
            updates["title"] = cleaned_title
        if is_set(dto.visibility):
            if dto.visibility not in {v.value for v in BankProblemVisibility}:
                raise InvalidPayloadError(
                    "Invalid visibility value.",
                    details={
                        "field": "visibility",
                        "allowed": [v.value for v in BankProblemVisibility],
                    },
                )
            updates["visibility"] = dto.visibility

        if is_set(dto.statement_format) or is_set(dto.statement_source):
            next_fmt = (
                dto.statement_format if is_set(dto.statement_format) else current.statement_format
            )
            next_src = (
                dto.statement_source if is_set(dto.statement_source) else current.statement_source
            )
            norm_src, rendered_html = render_statement(next_fmt, next_src)
            updates["statement_format"] = next_fmt.strip().upper()
            updates["statement_source"] = norm_src
            updates["statement_html"] = rendered_html

        spec_update = dto.default_grading_spec
        grading_plan = dto.grading_plan
        if grading_plan is not None and is_set(grading_plan.custom_scorer_file):
            scorer_path = grading_plan.custom_scorer_file.strip()
            if scorer_path:
                if spec_update is not None and is_set(spec_update.checker_type):
                    if spec_update.checker_type != CheckerType.CUSTOM_SCORER.value:
                        raise InvalidPayloadError(
                            "checker_type must be CUSTOM_SCORER when custom_scorer_file is set.",
                            details={"field": "checker_type"},
                        )
                elif spec_update is not None:
                    spec_update = replace(
                        spec_update,
                        checker_type=CheckerType.CUSTOM_SCORER.value,
                    )
                else:
                    spec_update = UpdateGradingSpecDTO(
                        checker_type=CheckerType.CUSTOM_SCORER.value,
                    )

        if spec_update is not None and spec_update.provided_changes():
            max_source_bytes = int(
                getattr(settings, "REEJUDGE_MAX_SOURCE_BYTES", DEFAULT_MAX_SOURCE_BYTES)
            )
            cur_spec = current.default_grading_spec
            eff_checker = (
                spec_update.checker_type
                if is_set(spec_update.checker_type)
                else cur_spec.checker_type
            )
            eff_eps = (
                spec_update.float_epsilon
                if is_set(spec_update.float_epsilon)
                else cur_spec.float_epsilon
            )
            if is_set(spec_update.starter_code):
                normalized_starter = validate_and_normalize_starter_code(
                    spec_update.starter_code,
                    max_source_bytes=max_source_bytes,
                )
                spec_update = replace(spec_update, starter_code=normalized_starter)
            validate_grading_spec_values(
                grading_type=spec_update.grading_type if is_set(spec_update.grading_type) else None,
                scoring_style=(
                    spec_update.scoring_style if is_set(spec_update.scoring_style) else None
                ),
                checker_type=spec_update.checker_type if is_set(spec_update.checker_type) else None,
                effective_checker_type=eff_checker,
                float_epsilon=(
                    spec_update.float_epsilon if is_set(spec_update.float_epsilon) else None
                ),
                has_float_epsilon=is_set(spec_update.float_epsilon),
                effective_float_epsilon=eff_eps,
                time_limit_ms=(
                    spec_update.time_limit_ms if is_set(spec_update.time_limit_ms) else None
                ),
                memory_limit_kb=(
                    spec_update.memory_limit_kb if is_set(spec_update.memory_limit_kb) else None
                ),
                allowed_languages=(
                    spec_update.allowed_languages if is_set(spec_update.allowed_languages) else None
                ),
                starter_code=spec_update.starter_code if is_set(spec_update.starter_code) else None,
                max_source_bytes=max_source_bytes,
            )

        with transaction.atomic():
            if updates:
                self._bank_repo.update_fields(bank_problem_id, updates)
            if spec_update is not None and spec_update.provided_changes():
                self._spec_repo.update_spec(current.default_grading_spec.id, spec_update)

        refreshed = self._bank_repo.get_by_id(
            bank_problem_id,
            actor_user_id=int(user.id or 0),
            is_global_staff=_is_global_staff(user),
            include_details=True,
        )
        assert refreshed is not None
        if self._manifest_port is not None:
            if grading_plan is not None and grading_plan.has_any():
                active_id, applied_plan = self._manifest_port.apply_grading_plan_for_spec(
                    refreshed.default_grading_spec,
                    grading_plan,
                    actor_user_id=int(user.id or 0),
                )
                refreshed = _attach_bank_grading_plan(
                    refreshed,
                    applied_plan,
                    active_bundle_id=active_id,
                )
            else:
                plan = self._manifest_port.get_grading_plan_for_spec(refreshed.default_grading_spec)
                refreshed = _attach_bank_grading_plan(refreshed, plan)
        return refreshed

    def delete_bank_problem(self, user: UserLike, bank_problem_id: int) -> None:
        current = self._bank_repo.get_by_id(
            bank_problem_id,
            actor_user_id=int(user.id or 0),
            is_global_staff=_is_global_staff(user),
            include_details=False,
        )
        if current is None:
            raise ResourceNotFoundError(
                "Bank problem not found.",
                details={"bank_problem_id": bank_problem_id},
            )
        if not self._can_edit_bank(user, current):
            raise PermissionDeniedError(
                "Only the bank problem owner or global staff may delete this bank problem.",
                details={"bank_problem_id": bank_problem_id},
            )
        placement_count = self._bank_repo.count_placements(bank_problem_id)
        if placement_count > 0:
            raise ConflictError(
                "Cannot delete a bank problem that is still attached to course units.",
                code="PROBLEM_IN_USE",
                details={
                    "bank_problem_id": bank_problem_id,
                    "placement_count": placement_count,
                },
            )
        self._bank_repo.delete_bank_problem(bank_problem_id)

    def preview_statement(
        self,
        *,
        statement_format: str,
        statement_source: str,
    ) -> tuple[str, str, str]:
        normalized_source, rendered_html = render_statement(statement_format, statement_source)
        return statement_format.strip().upper(), normalized_source, rendered_html

    def attach_placement_to_bank_problem(
        self,
        user: UserLike,
        problem_id: int,
        *,
        bank_problem_id: int | None = None,
        source_placement_id: int | None = None,
        reset_override: bool = True,
    ) -> ProblemConfigDTO:
        placement = self._problem_repo.get_by_id(problem_id)
        if placement is None:
            raise ResourceNotFoundError(
                "Problem placement not found.",
                details={"problem_id": problem_id},
            )
        if bank_problem_id is None and source_placement_id is None:
            raise InvalidPayloadError(
                "Either bank_problem_id or source_placement_id is required.",
                details={"fields": ["bank_problem_id", "source_placement_id"]},
            )

        target_root_id = bank_problem_id
        if target_root_id is None and source_placement_id is not None:
            source_placement = self._problem_repo.get_by_id(source_placement_id)
            if source_placement is None:
                raise ResourceNotFoundError(
                    "Source problem placement not found.",
                    details={"source_placement_id": source_placement_id},
                )
            if not self._access_port.is_course_staff(user, source_placement.course_id):
                raise PermissionDeniedError(
                    "You do not have course staff access to the source placement.",
                    details={"source_placement_id": source_placement_id},
                )
            target_root_id = source_placement.bank_problem_id

        assert target_root_id is not None
        target_bank = self.get_bank_problem(user, target_root_id)
        updated = self._problem_repo.attach_to_bank_problem(
            problem_id,
            target_bank.id,
            reset_override=reset_override,
        )
        assert updated is not None
        return updated

    def fork_placement_bank_problem(
        self,
        user: UserLike,
        problem_id: int,
        *,
        title: str | None = None,
        slug: str | None = None,
    ) -> ProblemConfigDTO:
        placement = self._problem_repo.get_by_id(problem_id)
        if placement is None:
            raise ResourceNotFoundError(
                "Problem placement not found.",
                details={"problem_id": problem_id},
            )
        source_bank = self._bank_repo.get_by_id(
            placement.bank_problem_id,
            actor_user_id=int(user.id or 0),
            is_global_staff=_is_global_staff(user),
            include_details=False,
        )
        if source_bank is None:
            raise ResourceNotFoundError(
                "Canonical bank problem not found.",
                details={"bank_problem_id": placement.bank_problem_id},
            )

        actor_id = int(user.id or 0)
        new_title = (title or "").strip() or f"{source_bank.title} (Fork)"
        new_slug = (slug or "").strip() or f"{source_bank.slug}-fork"

        with transaction.atomic():
            cloned_spec = self._spec_repo.clone_spec(
                placement.effective_grading_spec_id,
                label="Default",
                actor_user_id=actor_id,
            )
            assert cloned_spec is not None
            forked_bank = self._bank_repo.create_bank_problem(
                CreateBankProblemDTO(
                    slug=new_slug,
                    title=new_title,
                    owner_user_id=actor_id,
                    statement_format=source_bank.statement_format,
                    statement_source=source_bank.statement_source,
                    visibility=source_bank.visibility,
                ),
                normalized_source=source_bank.statement_source,
                rendered_html=source_bank.statement_html,
                existing_grading_spec_id=cloned_spec.id,
                forked_from_id=source_bank.id,
            )
            self._asset_repo.clone_assets_to_bank_problem(
                source_bank_problem_id=source_bank.id,
                target_bank_problem_id=forked_bank.id,
                actor_user_id=actor_id,
            )
            rewritten_source = rewrite_statement_asset_urls(
                source_bank.statement_source,
                source_bank.id,
                forked_bank.id,
            )
            rewritten_html = rewrite_statement_asset_urls(
                source_bank.statement_html,
                source_bank.id,
                forked_bank.id,
            )
            if (
                rewritten_source != source_bank.statement_source
                or rewritten_html != source_bank.statement_html
            ):
                self._bank_repo.update_fields(
                    forked_bank.id,
                    {
                        "statement_source": rewritten_source,
                        "statement_html": rewritten_html,
                    },
                )
            updated = self._problem_repo.attach_to_bank_problem(
                problem_id,
                forked_bank.id,
                reset_override=True,
            )
        assert updated is not None
        return updated

    def create_grading_override(
        self,
        problem_id: int,
        *,
        actor_user_id: int = 0,
        label: str = "",
    ) -> ProblemConfigDTO:
        placement = self._problem_repo.get_by_id(problem_id)
        if placement is None:
            raise ResourceNotFoundError(
                "Problem placement not found.",
                details={"problem_id": problem_id},
            )
        if placement.is_grading_overridden:
            return placement

        cloned_spec = self._spec_repo.clone_spec(
            placement.default_grading_spec_id,
            label=label.strip() or f"Override for placement #{placement.id}",
            actor_user_id=actor_user_id,
        )
        assert cloned_spec is not None
        updated = self._problem_repo.set_grading_spec_override(problem_id, cloned_spec.id)
        assert updated is not None
        return updated

    def reset_grading_override(self, problem_id: int) -> ProblemConfigDTO:
        placement = self._problem_repo.get_by_id(problem_id)
        if placement is None:
            raise ResourceNotFoundError(
                "Problem placement not found.",
                details={"problem_id": problem_id},
            )
        if not placement.is_grading_overridden:
            return placement
        updated = self._problem_repo.set_grading_spec_override(problem_id, None)
        assert updated is not None
        return updated
