from __future__ import annotations

import logging
from dataclasses import replace

from django.conf import settings
from django.db import transaction

from reejudge.core.constants import DEFAULT_MAX_SOURCE_BYTES
from reejudge.core.enums import (
    AttachBankProblemMode,
    BankProblemVisibility,
    CheckerType,
)
from reejudge.core.errors.exceptions import (
    ConflictError,
    InvalidPayloadError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import CourseAccessPort, UserLike
from reejudge.core.types import is_set
from reejudge.modules.problems.dtos.bank_problem_dto import (
    BankProblemDTO,
    BankProblemFilterDTO,
    BankProblemPageDTO,
    CreateBankProblemDTO,
    UpdateBankProblemDTO,
)
from reejudge.modules.problems.dtos.problem_config_dto import (
    AutoPopulatePlanDTO,
    ProblemConfigDTO,
    ProblemGradingPlanDTO,
)
from reejudge.modules.problems.helpers.config_validation_helper import (
    validate_grading_spec_values,
)
from reejudge.modules.problems.helpers.slug_helper import normalize_slug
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
    return replace(
        bank,
        active_bundle_id=active_bundle_id
        if active_bundle_id is not None
        else bank.active_bundle_id,
        test_data=plan.test_data,
        subtask_points=plan.subtask_points,
        custom_scorer_file=plan.custom_scorer_file,
        communicator_file=plan.communicator_file,
    )


class BankProblemService:
    def __init__(
        self,
        bank_repo: BankProblemRepository | None = None,
        asset_repo: BankProblemAssetRepository | None = None,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        access_port: CourseAccessPort | None = None,
        manifest_port: ProblemBundleManifestPort | None = None,
    ) -> None:
        self._bank_repo = bank_repo if bank_repo is not None else BankProblemRepository()
        self._asset_repo = asset_repo if asset_repo is not None else BankProblemAssetRepository()
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._access_port: CourseAccessPort = (
            access_port if access_port is not None else get_course_access_adapter()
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
        slug = normalize_slug(dto.slug, fallback="")
        title = dto.title.strip() or slug
        if not slug:
            raise InvalidPayloadError("slug must not be empty.", details={"field": "slug"})
        if self._bank_repo.slug_exists(slug):
            raise ConflictError(
                "Slug is already taken.",
                code="SLUG_ALREADY_EXISTS",
                details={"field": "slug", "slug": slug},
            )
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
                "Fork this problem into an independent copy instead.",
                details={"bank_problem_id": bank_problem_id},
            )
        return bank

    def get_bank_problem(self, user: UserLike, bank_problem_id: int) -> BankProblemDTO:
        bank = self.require_readable_bank_problem(user, bank_problem_id, include_details=True)
        if self._manifest_port is not None:
            plan = self._manifest_port.get_grading_plan_for_bank(bank)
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
        return self._manifest_port.auto_populate_plan_for_bank(
            bank,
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
            cleaned_slug = normalize_slug(dto.slug, fallback="")
            if not cleaned_slug:
                raise InvalidPayloadError("slug must not be empty.", details={"field": "slug"})
            if self._bank_repo.slug_exists(
                cleaned_slug,
                exclude_bank_problem_id=bank_problem_id,
            ):
                raise ConflictError(
                    "Slug is already taken.",
                    code="SLUG_ALREADY_EXISTS",
                    details={"field": "slug", "slug": cleaned_slug},
                )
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

        normalized_dto = dto
        grading_plan = dto.grading_plan
        if grading_plan is not None and is_set(grading_plan.custom_scorer_file):
            scorer_path = grading_plan.custom_scorer_file.strip()
            if scorer_path:
                if is_set(normalized_dto.checker_type):
                    if normalized_dto.checker_type != CheckerType.CUSTOM_SCORER.value:
                        raise InvalidPayloadError(
                            "checker_type must be CUSTOM_SCORER when custom_scorer_file is set.",
                            details={"field": "checker_type"},
                        )
                else:
                    normalized_dto = replace(
                        normalized_dto,
                        checker_type=CheckerType.CUSTOM_SCORER.value,
                    )

        grading_keys = (
            "grading_type",
            "scoring_style",
            "checker_type",
            "float_epsilon",
            "time_limit_ms",
            "memory_limit_kb",
            "allowed_languages",
            "starter_code",
        )
        has_grading_changes = any(is_set(getattr(normalized_dto, key)) for key in grading_keys)
        if has_grading_changes:
            max_source_bytes = int(
                getattr(settings, "REEJUDGE_MAX_SOURCE_BYTES", DEFAULT_MAX_SOURCE_BYTES)
            )
            eff_checker = (
                normalized_dto.checker_type
                if is_set(normalized_dto.checker_type)
                else current.checker_type
            )
            eff_eps = (
                normalized_dto.float_epsilon
                if is_set(normalized_dto.float_epsilon)
                else current.float_epsilon
            )
            if is_set(normalized_dto.starter_code):
                normalized_starter = validate_and_normalize_starter_code(
                    normalized_dto.starter_code,
                    max_source_bytes=max_source_bytes,
                )
                normalized_dto = replace(normalized_dto, starter_code=normalized_starter)
            validate_grading_spec_values(
                grading_type=(
                    normalized_dto.grading_type if is_set(normalized_dto.grading_type) else None
                ),
                scoring_style=(
                    normalized_dto.scoring_style if is_set(normalized_dto.scoring_style) else None
                ),
                checker_type=(
                    normalized_dto.checker_type if is_set(normalized_dto.checker_type) else None
                ),
                effective_checker_type=eff_checker,
                float_epsilon=(
                    normalized_dto.float_epsilon if is_set(normalized_dto.float_epsilon) else None
                ),
                has_float_epsilon=is_set(normalized_dto.float_epsilon),
                effective_float_epsilon=eff_eps,
                time_limit_ms=(
                    normalized_dto.time_limit_ms if is_set(normalized_dto.time_limit_ms) else None
                ),
                memory_limit_kb=(
                    normalized_dto.memory_limit_kb
                    if is_set(normalized_dto.memory_limit_kb)
                    else None
                ),
                allowed_languages=(
                    normalized_dto.allowed_languages
                    if is_set(normalized_dto.allowed_languages)
                    else None
                ),
                starter_code=(
                    normalized_dto.starter_code if is_set(normalized_dto.starter_code) else None
                ),
                max_source_bytes=max_source_bytes,
            )
            for key in grading_keys:
                val = getattr(normalized_dto, key)
                if is_set(val):
                    updates[key] = val

        if updates:
            self._bank_repo.update_fields(bank_problem_id, updates)

        refreshed = self._bank_repo.get_by_id(
            bank_problem_id,
            actor_user_id=int(user.id or 0),
            is_global_staff=_is_global_staff(user),
            include_details=True,
        )
        assert refreshed is not None
        if self._manifest_port is not None:
            if grading_plan is not None and grading_plan.has_any():
                active_id, applied_plan = self._manifest_port.apply_grading_plan_for_bank(
                    refreshed,
                    grading_plan,
                    actor_user_id=int(user.id or 0),
                )
                refreshed = _attach_bank_grading_plan(
                    refreshed,
                    applied_plan,
                    active_bundle_id=active_id,
                )
            else:
                plan = self._manifest_port.get_grading_plan_for_bank(refreshed)
                refreshed = _attach_bank_grading_plan(refreshed, plan)
        return refreshed

    def delete_bank_problem(self, user: UserLike, bank_problem_id: int) -> None:
        current = self.require_editable_bank_problem(user, bank_problem_id)
        del current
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

    def fork_bank_problem(
        self,
        user: UserLike,
        source_bank_problem_id: int,
        *,
        title: str | None = None,
        slug: str | None = None,
        visibility: str | None = None,
    ) -> BankProblemDTO:
        source_bank = self.require_readable_bank_problem(
            user,
            source_bank_problem_id,
            include_details=False,
        )
        resolved_visibility = visibility or source_bank.visibility
        if resolved_visibility not in {v.value for v in BankProblemVisibility}:
            raise InvalidPayloadError(
                "Invalid visibility value.",
                details={
                    "field": "visibility",
                    "allowed": [v.value for v in BankProblemVisibility],
                },
            )

        actor_id = int(user.id or 0)
        new_title = (title or "").strip() or f"{source_bank.title} (Fork)"
        raw_explicit_slug = (slug or "").strip()
        if raw_explicit_slug:
            new_slug = normalize_slug(raw_explicit_slug, fallback="")
            if self._bank_repo.slug_exists(new_slug):
                raise ConflictError(
                    "Slug is already taken.",
                    code="SLUG_ALREADY_EXISTS",
                    details={"field": "slug", "slug": new_slug},
                )
        else:
            new_slug = self._bank_repo.allocate_unique_slug(f"{source_bank.slug}-fork")

        with transaction.atomic():
            forked_bank = self._bank_repo.create_bank_problem(
                CreateBankProblemDTO(
                    slug=new_slug,
                    title=new_title,
                    owner_user_id=actor_id,
                    statement_format=source_bank.statement_format,
                    statement_source=source_bank.statement_source,
                    visibility=resolved_visibility,
                    grading_type=source_bank.grading_type,
                    scoring_style=source_bank.scoring_style,
                    checker_type=source_bank.checker_type,
                    float_epsilon=source_bank.float_epsilon,
                    time_limit_ms=source_bank.time_limit_ms,
                    memory_limit_kb=source_bank.memory_limit_kb,
                    allowed_languages=source_bank.allowed_languages,
                    starter_code=dict(source_bank.starter_code),
                ),
                normalized_source=source_bank.statement_source,
                rendered_html=source_bank.statement_html,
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
            self._bank_repo.clone_active_bundle(
                source_bank_problem_id=source_bank.id,
                target_bank_problem_id=forked_bank.id,
                actor_user_id=actor_id,
            )

        reloaded = self._bank_repo.get_by_id(
            forked_bank.id,
            actor_user_id=actor_id,
            is_global_staff=_is_global_staff(user),
            include_details=True,
        )
        assert reloaded is not None
        if self._manifest_port is not None:
            plan = self._manifest_port.get_grading_plan_for_bank(reloaded)
            reloaded = _attach_bank_grading_plan(reloaded, plan)
        return reloaded

    def attach_placement_to_bank_problem(
        self,
        user: UserLike,
        problem_id: int,
        *,
        bank_problem_id: int | None = None,
        source_placement_id: int | None = None,
        mode: str = AttachBankProblemMode.LINK.value,
        title: str | None = None,
        slug: str | None = None,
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
        if mode not in {m.value for m in AttachBankProblemMode}:
            raise InvalidPayloadError(
                "Invalid attach mode.",
                details={"field": "mode", "allowed": [m.value for m in AttachBankProblemMode]},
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
        if mode == AttachBankProblemMode.FORK.value:
            forked = self.fork_bank_problem(
                user,
                target_root_id,
                title=title,
                slug=slug,
            )
            target_bank_id = forked.id
        else:
            target_bank = self.require_readable_bank_problem(user, target_root_id)
            target_bank_id = target_bank.id

        updated = self._problem_repo.attach_to_bank_problem(problem_id, target_bank_id)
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
        forked = self.fork_bank_problem(
            user,
            placement.bank_problem_id,
            title=title,
            slug=slug,
        )
        updated = self._problem_repo.attach_to_bank_problem(problem_id, forked.id)
        assert updated is not None
        return updated
