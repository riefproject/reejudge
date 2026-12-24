from __future__ import annotations

from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.modules.problems.dtos.directory_dto import (
    ProblemDirectoryFilterDTO,
    ProblemDirectoryPageDTO,
    ProblemDirectorySyncResultDTO,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.interfaces.directory_port import (
    ProblemDirectoryStorePort,
    ProblemMetadataSyncPort,
)
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)


class ProblemDirectoryService:
    """Lists, filters, and synchronizes per-course problem directory entries."""

    def __init__(
        self,
        repository: ProblemConfigRepositoryPort | None = None,
        directory_store: ProblemDirectoryStorePort | None = None,
        metadata_sync: ProblemMetadataSyncPort | None = None,
    ) -> None:
        self._repository: ProblemConfigRepositoryPort = (
            repository if repository is not None else ProblemConfigRepository()
        )
        self._directory_store = directory_store
        self._metadata_sync = metadata_sync

    def list_course_problems(
        self,
        course_id: str,
        filters: ProblemDirectoryFilterDTO | None = None,
    ) -> ProblemDirectoryPageDTO:
        normalized = course_id.strip()
        if not normalized:
            raise InvalidPayloadError(
                "course_id is required.",
                details={"field": "course_id"},
            )
        effective = filters if filters is not None else ProblemDirectoryFilterDTO()
        if (
            not effective.has_filters()
            and self._directory_store is not None
            and self._repository.count_by_course(normalized) == 0
        ):
            self.sync_course_problems(normalized)
        return self._repository.search_directory(normalized, effective)

    def sync_course_problems(self, course_id: str) -> ProblemDirectorySyncResultDTO:
        normalized = course_id.strip()
        if not normalized:
            raise InvalidPayloadError(
                "course_id is required.",
                details={"field": "course_id"},
            )
        blocks = (
            self._directory_store.list_course_problem_blocks(normalized)
            if self._directory_store is not None
            else []
        )
        created_count = 0
        updated_count = 0
        for block in blocks:
            dto, created, updated = self._repository.upsert_directory_metadata(block)
            if created:
                created_count += 1
            elif updated:
                updated_count += 1
            if self._metadata_sync is not None and (created or updated):
                self._metadata_sync.sync_problem_metadata(
                    dto.id,
                    course_id=dto.course_id,
                    problem_title=dto.title or dto.slug,
                    problem_slug=dto.slug,
                    chapter=dto.chapter,
                )
        total_problems = self._repository.count_by_course(normalized)
        return ProblemDirectorySyncResultDTO(
            course_id=normalized,
            synced_count=len(blocks),
            created_count=created_count,
            updated_count=updated_count,
            total_problems=total_problems,
        )
