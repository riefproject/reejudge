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
from reejudge.modules.problems.helpers.config_validation_helper import (
    to_problem_summary,
    validate_problem_config_update,
)
from reejudge.modules.problems.helpers.starter_code_helper import (
    validate_and_normalize_starter_code,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.interfaces.manifest_port import ProblemBundleManifestPort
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
    ) -> None:
        self._repository: ProblemConfigRepositoryPort = (
            repository if repository is not None else ProblemConfigRepository()
        )
        self._manifest_port = manifest_port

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
        return to_problem_summary(config)

    def get_admin_config(self, problem_id: int) -> ProblemConfigDTO:
        config = self._repository.get_by_id(problem_id)
        if config is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        if self._manifest_port is not None:
            plan = self._manifest_port.get_grading_plan(config)
            return _attach_grading_plan(config, plan)
        return config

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

        if self._manifest_port is not None:
            if grading_plan is not None and grading_plan.has_any():
                active_id, applied_plan = self._manifest_port.apply_grading_plan(
                    updated,
                    grading_plan,
                    actor_user_id=actor_user_id,
                )
                return _attach_grading_plan(updated, applied_plan, active_bundle_id=active_id)
            plan = self._manifest_port.get_grading_plan(updated)
            return _attach_grading_plan(updated, plan)
        return updated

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
    ) -> ProblemConfigDTO:
        config, _ = self._repository.get_or_create_for_usage_key(
            usage_key=usage_key.strip(),
            course_id=course_id.strip(),
            slug=slug.strip() or "problem",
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
