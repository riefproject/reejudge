from __future__ import annotations

from dataclasses import replace

from django.conf import settings

from reejudge.core.constants import DEFAULT_MAX_SOURCE_BYTES
from reejudge.core.contest_registry import get_contest_context_resolver
from reejudge.core.enums import CheckerType, GradingEditScope
from reejudge.core.errors.exceptions import (
    ConflictError,
    ContestNotStartedError,
    ExamBankLockedError,
    ExamSessionLockedError,
    InvalidPayloadError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.types import is_set
from reejudge.modules.problems.dtos.problem_config_dto import (
    AutoPopulatePlanDTO,
    ProblemConfigDTO,
    ProblemGradingPlanDTO,
    ProblemSummaryDTO,
    UpdateProblemConfigDTO,
)
from reejudge.modules.problems.helpers.config_validation_helper import (
    to_problem_summary,
    validate_problem_config_update,
)
from reejudge.modules.problems.helpers.slug_helper import normalize_slug
from reejudge.modules.problems.helpers.starter_code_helper import (
    validate_and_normalize_starter_code,
)
from reejudge.modules.problems.helpers.statement_render_helper import render_statement
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.interfaces.directory_port import ProblemMetadataSyncPort
from reejudge.modules.problems.interfaces.manifest_port import ProblemBundleManifestPort
from reejudge.modules.problems.repositories.bank_problem_repository import BankProblemRepository
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)

_GRADING_MUTATION_FIELDS = frozenset(
    {
        "grading_type",
        "scoring_style",
        "checker_type",
        "float_epsilon",
        "time_limit_ms",
        "memory_limit_kb",
        "allowed_languages",
        "starter_code",
    }
)


def _attach_grading_plan(
    config: ProblemConfigDTO,
    plan: ProblemGradingPlanDTO,
    *,
    active_bundle_id: int | None = None,
) -> ProblemConfigDTO:
    return replace(
        config,
        active_bundle_id=active_bundle_id
        if active_bundle_id is not None
        else config.active_bundle_id,
        test_data=plan.test_data,
        subtask_points=plan.subtask_points,
        custom_scorer_file=plan.custom_scorer_file,
        communicator_file=plan.communicator_file,
    )


class ProblemConfigService:
    def __init__(
        self,
        repository: ProblemConfigRepositoryPort | None = None,
        manifest_port: ProblemBundleManifestPort | None = None,
        metadata_sync: ProblemMetadataSyncPort | None = None,
        bank_repo: BankProblemRepository | None = None,
        contest_deadline_resolver: object | None = None,
    ) -> None:
        self._repository: ProblemConfigRepositoryPort = (
            repository if repository is not None else ProblemConfigRepository()
        )
        self._manifest_port = manifest_port
        self._metadata_sync = metadata_sync
        self._bank_repo = bank_repo if bank_repo is not None else BankProblemRepository()
        self._contest_deadline_resolver = (
            contest_deadline_resolver
            if contest_deadline_resolver is not None
            else (get_contest_context_resolver() if repository is None else None)
        )

    def get_by_usage_key(
        self,
        usage_key: str,
        *,
        is_staff: bool = True,
        user_id: int | None = None,
    ) -> ProblemSummaryDTO:
        normalized = usage_key.strip()
        if not normalized:
            raise InvalidPayloadError(
                "usage_key query parameter is required.",
                details={"field": "usage_key"},
            )
        config = self._repository.get_by_usage_key(normalized)
        if config is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"usage_key": normalized},
            )
        if not is_staff:
            self._enforce_learner_exam_access(config, user_id=user_id)
        return to_problem_summary(config)

    def _enforce_learner_exam_access(
        self,
        config: ProblemConfigDTO,
        *,
        user_id: int | None,
    ) -> None:
        resolver = self._contest_deadline_resolver
        if resolver is None:
            return
        now = utc_now()
        get_block = getattr(resolver, "get_exam_window_block", None)
        if callable(get_block):
            block = get_block(config.id, user_id=user_id, now=now)
            if block is not None and block.reason == "NOT_STARTED":
                raise ContestNotStartedError(
                    "This exam contest has not started yet.",
                    details={
                        "contest_id": block.contest_id,
                        "contest_title": block.contest_title,
                        "start_time": block.start_time.isoformat(),
                        "end_time": block.end_time.isoformat(),
                    },
                )
        if user_id is not None:
            activate = getattr(resolver, "activate_or_get_exam_session", None)
            if callable(activate):
                session = activate(user_id, config.id, now=now)
                if session is not None and config.id not in session.allowed_problem_ids:
                    raise ExamSessionLockedError(
                        "You have an active exam session; other problems are temporarily locked.",
                        details={
                            "contest_id": session.contest_id,
                            "contest_title": session.contest_title,
                            "course_id": session.course_id,
                            "allowed_problem_ids": sorted(session.allowed_problem_ids),
                            "started_at": session.started_at.isoformat(),
                            "ends_at": session.ends_at.isoformat(),
                        },
                    )
        list_locks = getattr(resolver, "list_active_exam_bank_locks", None)
        if callable(list_locks) and config.bank_problem_id is not None:
            locks = tuple(list_locks(now=now))
            if not any(config.id in lock.exam_problem_ids for lock in locks):
                for lock in locks:
                    if config.bank_problem_id in lock.exam_bank_problem_ids:
                        raise ExamBankLockedError(
                            "This problem shares a bank problem with an active exam "
                            "and is temporarily locked.",
                            details={
                                "contest_id": lock.contest_id,
                                "contest_title": lock.contest_title,
                                "start_time": lock.start_time.isoformat(),
                                "end_time": lock.end_time.isoformat(),
                            },
                        )

    def get_admin_config(self, problem_id: int) -> ProblemConfigDTO:
        config = self._repository.get_by_id(problem_id)
        if config is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        if self._manifest_port is not None:
            plan = self._manifest_port.get_grading_plan(config)
            config = _attach_grading_plan(config, plan)
        return config

    def update_admin_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
        *,
        actor_user_id: int = 0,
        actor_is_global_staff: bool = True,
    ) -> ProblemConfigDTO:
        current = self._repository.get_by_id(problem_id)
        if current is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        max_source_bytes = int(
            getattr(settings, "REEJUDGE_MAX_SOURCE_BYTES", DEFAULT_MAX_SOURCE_BYTES)
        )
        normalized_dto = dto
        if is_set(dto.starter_code):
            normalized_starter = validate_and_normalize_starter_code(
                dto.starter_code,
                max_source_bytes=max_source_bytes,
            )
            normalized_dto = replace(normalized_dto, starter_code=normalized_starter)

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

        if is_set(normalized_dto.slug):
            cleaned_slug = normalize_slug(normalized_dto.slug, fallback="")
            normalized_dto = replace(normalized_dto, slug=cleaned_slug)

        validate_problem_config_update(
            current,
            normalized_dto,
            max_source_bytes=max_source_bytes,
        )

        changes = normalized_dto.provided_changes()
        has_slug_change = is_set(normalized_dto.slug) and normalized_dto.slug != current.slug
        has_grading_changes = bool(set(changes) & _GRADING_MUTATION_FIELDS) or (
            grading_plan is not None and grading_plan.has_any()
        )
        has_statement_changes = is_set(normalized_dto.statement_format) or is_set(
            normalized_dto.statement_source
        )

        scope = normalized_dto.grading_edit_scope or GradingEditScope.AUTO.value
        if scope not in {s.value for s in GradingEditScope}:
            raise InvalidPayloadError(
                f"Invalid grading_edit_scope '{scope}'.",
                details={
                    "field": "grading_edit_scope",
                    "allowed": [s.value for s in GradingEditScope],
                },
            )

        if (
            has_statement_changes or has_grading_changes or has_slug_change
        ) and current.shared_placement_count > 1:
            if scope != GradingEditScope.UPDATE_BANK.value:
                raise ConflictError(
                    "This canonical bank problem is shared across multiple course units. "
                    "Fork it into an independent copy for this unit, or pass "
                    "grading_edit_scope='UPDATE_BANK' to update all linked units.",
                    code="SHARED_PROBLEM_FORK_REQUIRED",
                    details={
                        "bank_problem_id": current.bank_problem_id,
                        "shared_placement_count": current.shared_placement_count,
                    },
                )
            self._require_bank_edit_permission(
                current.bank_problem_id,
                actor_user_id=actor_user_id,
                actor_is_global_staff=actor_is_global_staff,
            )

        if (
            has_slug_change
            and is_set(normalized_dto.slug)
            and self._bank_repo.slug_exists(
                normalized_dto.slug,
                exclude_bank_problem_id=current.bank_problem_id,
            )
        ):
            raise ConflictError(
                "Slug is already taken.",
                code="SLUG_ALREADY_EXISTS",
                details={"field": "slug", "slug": normalized_dto.slug},
            )

        rendered_statement: tuple[str, str, str] | None = None
        if has_statement_changes:
            next_fmt = (
                normalized_dto.statement_format
                if is_set(normalized_dto.statement_format)
                else current.statement_format
            )
            next_src = (
                normalized_dto.statement_source
                if is_set(normalized_dto.statement_source)
                else current.statement_source
            )
            norm_src, stmt_html = render_statement(next_fmt, next_src)
            rendered_statement = (next_fmt.strip().upper(), norm_src, stmt_html)

        updated = self._repository.update_config(
            problem_id,
            normalized_dto,
            rendered_statement=rendered_statement,
        )
        if updated is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )

        if self._metadata_sync is not None and (
            updated.slug != current.slug
            or updated.title != current.title
            or updated.chapter != current.chapter
            or updated.subchapter != current.subchapter
            or updated.course_id != current.course_id
        ):
            self._metadata_sync.sync_problem_metadata(
                updated.id,
                course_id=updated.course_id,
                problem_title=updated.title or updated.slug,
                problem_slug=updated.slug,
                chapter=updated.chapter,
                subchapter=updated.subchapter,
            )

        if self._manifest_port is not None:
            if grading_plan is not None and grading_plan.has_any():
                active_id, applied_plan = self._manifest_port.apply_grading_plan(
                    updated,
                    grading_plan,
                    actor_user_id=actor_user_id,
                )
                updated = _attach_grading_plan(updated, applied_plan, active_bundle_id=active_id)
            else:
                plan = self._manifest_port.get_grading_plan(updated)
                updated = _attach_grading_plan(updated, plan)
        return updated

    def _require_bank_edit_permission(
        self,
        bank_problem_id: int,
        *,
        actor_user_id: int,
        actor_is_global_staff: bool,
    ) -> None:
        if actor_is_global_staff:
            return
        bank = self._bank_repo.get_by_id(
            bank_problem_id,
            actor_user_id=actor_user_id,
            is_global_staff=False,
        )
        if bank is not None and not bank.can_edit:
            raise PermissionDeniedError(
                "Only the canonical bank problem owner or global staff may update "
                "this shared problem.",
                details={"bank_problem_id": bank_problem_id},
            )

    def auto_populate_grading_plan(
        self,
        problem_id: int,
        *,
        grading_type: str | None = None,
        scoring_style: str | None = None,
    ) -> AutoPopulatePlanDTO:
        config = self._repository.get_by_id(problem_id)
        if config is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        if self._manifest_port is None:
            return AutoPopulatePlanDTO()
        return self._manifest_port.auto_populate_plan(
            config,
            grading_type=grading_type,
            scoring_style=scoring_style,
        )

    def ensure_problem_for_usage_key(
        self,
        *,
        usage_key: str,
        course_id: str,
        slug: str,
        title: str = "",
        chapter: str = "",
        subchapter: str = "",
    ) -> ProblemConfigDTO:
        config, _ = self._repository.get_or_create_for_usage_key(
            usage_key=usage_key.strip(),
            course_id=course_id.strip(),
            slug=slug.strip() or "problem",
            title=title.strip(),
            chapter=chapter.strip(),
            subchapter=subchapter.strip(),
        )
        return config

    def resolve_course_id(self, problem_id: int) -> str:
        config = self._repository.get_by_id(problem_id)
        return config.course_id if config is not None else ""

    def resolve_course_id_by_usage_key(self, usage_key: str) -> str:
        normalized = usage_key.strip()
        if not normalized:
            return ""
        config = self._repository.get_by_usage_key(normalized)
        return config.course_id if config is not None else ""
