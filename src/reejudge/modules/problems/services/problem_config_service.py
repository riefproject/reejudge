from __future__ import annotations

from dataclasses import replace

from django.conf import settings

from reejudge.core.constants import DEFAULT_MAX_SOURCE_BYTES
from reejudge.core.errors.exceptions import InvalidPayloadError, ResourceNotFoundError
from reejudge.core.types import is_set
from reejudge.modules.problems.dtos.problem_config_dto import (
    ProblemConfigDTO,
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
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)


class ProblemConfigService:
    def __init__(
        self,
        repository: ProblemConfigRepositoryPort | None = None,
    ) -> None:
        self._repository: ProblemConfigRepositoryPort = (
            repository if repository is not None else ProblemConfigRepository()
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
        return to_problem_summary(config)

    def get_admin_config(self, problem_id: int) -> ProblemConfigDTO:
        config = self._repository.get_by_id(problem_id)
        if config is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        return config

    def update_admin_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
    ) -> ProblemConfigDTO:
        current = self.get_admin_config(problem_id)
        max_source_bytes = int(
            getattr(settings, "REEJUDGE_MAX_SOURCE_BYTES", DEFAULT_MAX_SOURCE_BYTES)
        )
        normalized_dto = dto
        if is_set(dto.starter_code):
            normalized_starter = validate_and_normalize_starter_code(
                dto.starter_code,
                max_source_bytes=max_source_bytes,
            )
            normalized_dto = replace(dto, starter_code=normalized_starter)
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
        return updated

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
