from __future__ import annotations

from dataclasses import replace

from django.conf import settings

from reejudge.core.constants import DEFAULT_MAX_SOURCE_BYTES
from reejudge.core.enums import CheckerType
from reejudge.core.errors.exceptions import InvalidPayloadError, ResourceNotFoundError
from reejudge.core.types import is_set
from reejudge.modules.problems.dtos.problem_config_dto import (
    AutoPopulatePlanDTO,
    ProblemConfigDTO,
    ProblemGradingPlanDTO,
    ProblemSummaryDTO,
    UpdateProblemConfigDTO,
)
from reejudge.modules.problems.dtos.statement_dto import HtmlBlockOptionDTO
from reejudge.modules.problems.helpers.config_validation_helper import (
    to_problem_summary,
    validate_problem_config_update,
)
from reejudge.modules.problems.helpers.starter_code_helper import (
    validate_and_normalize_starter_code,
)
from reejudge.modules.problems.helpers.statement_helper import (
    merge_html_block_options,
    normalize_statement_usage_key,
    resolve_statement_state,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.interfaces.directory_port import ProblemMetadataSyncPort
from reejudge.modules.problems.interfaces.manifest_port import ProblemBundleManifestPort
from reejudge.modules.problems.interfaces.statement_port import StatementStorePort
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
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
        statement_store: StatementStorePort | None = None,
        metadata_sync: ProblemMetadataSyncPort | None = None,
    ) -> None:
        self._repository: ProblemConfigRepositoryPort = (
            repository if repository is not None else ProblemConfigRepository()
        )
        self._manifest_port = manifest_port
        self._statement_store = statement_store
        self._metadata_sync = metadata_sync

    def _attach_statement(self, config: ProblemConfigDTO) -> ProblemConfigDTO:
        resolved = (
            self._statement_store.get_html_block(config.statement_usage_key)
            if self._statement_store is not None and config.statement_usage_key
            else None
        )
        statement_status, statement_html = resolve_statement_state(
            config.statement_usage_key,
            resolved,
        )
        return replace(
            config,
            statement_html=statement_html,
            statement_status=statement_status,
        )

    def get_by_usage_key(self, usage_key: str) -> ProblemSummaryDTO:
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
        return to_problem_summary(self._attach_statement(config))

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
        return self._attach_statement(config)

    def update_admin_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
        *,
        actor_user_id: int = 0,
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

        if is_set(dto.statement_usage_key):
            normalized_statement_key = normalize_statement_usage_key(dto.statement_usage_key)
            if normalized_statement_key is not None:
                existing = self._repository.get_by_course_and_statement_usage_key(
                    current.course_id,
                    normalized_statement_key,
                )
                if existing is not None and existing.id != current.id:
                    raise InvalidPayloadError(
                        "HTML statement block is already linked to another problem in this course.",
                        details={
                            "field": "statement_usage_key",
                            "linked_problem_id": existing.id,
                        },
                    )
            normalized_dto = replace(
                normalized_dto,
                statement_usage_key=normalized_statement_key,
            )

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

        validate_problem_config_update(
            current,
            normalized_dto,
            max_source_bytes=max_source_bytes,
        )
        updated = self._repository.update_config(problem_id, normalized_dto)
        if updated is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )

        if is_set(normalized_dto.statement_usage_key) and self._statement_store is not None:
            previous_key = current.statement_usage_key
            new_key = updated.statement_usage_key
            should_restore = (
                bool(normalized_dto.restore_statement_visibility)
                if is_set(normalized_dto.restore_statement_visibility)
                else False
            )
            if previous_key and previous_key != new_key and should_restore:
                self._statement_store.set_staff_only_visibility(
                    previous_key,
                    visible_to_staff_only=False,
                    actor_user_id=actor_user_id,
                )
            if new_key:
                self._statement_store.set_staff_only_visibility(
                    new_key,
                    visible_to_staff_only=True,
                    actor_user_id=actor_user_id,
                )

        if self._metadata_sync is not None and (
            updated.slug != current.slug
            or updated.title != current.title
            or updated.chapter != current.chapter
            or updated.course_id != current.course_id
        ):
            self._metadata_sync.sync_problem_metadata(
                updated.id,
                course_id=updated.course_id,
                problem_title=updated.title or updated.slug,
                problem_slug=updated.slug,
                chapter=updated.chapter,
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
        return self._attach_statement(updated)

    def list_course_html_blocks(
        self,
        course_id: str,
        *,
        problem_id: int | None = None,
    ) -> list[HtmlBlockOptionDTO]:
        normalized = course_id.strip()
        if not normalized:
            raise InvalidPayloadError(
                "course_id is required.",
                details={"field": "course_id"},
            )
        problem_usage_key: str | None = None
        if problem_id is not None:
            problem = self._repository.get_by_id(problem_id)
            if problem is None or problem.course_id != normalized:
                raise ResourceNotFoundError(
                    "Problem configuration not found.",
                    details={"problem_id": problem_id, "course_id": normalized},
                )
            problem_usage_key = problem.usage_key
        blocks = (
            self._statement_store.list_course_html_blocks(
                normalized,
                problem_usage_key=problem_usage_key,
            )
            if self._statement_store is not None
            else []
        )
        course_problems = self._repository.list_by_course(normalized)
        return merge_html_block_options(blocks, course_problems)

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
    ) -> ProblemConfigDTO:
        config, _ = self._repository.get_or_create_for_usage_key(
            usage_key=usage_key.strip(),
            course_id=course_id.strip(),
            slug=slug.strip() or "problem",
            title=title.strip(),
            chapter=chapter.strip(),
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
