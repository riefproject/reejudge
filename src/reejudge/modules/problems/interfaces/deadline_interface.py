from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from reejudge.modules.problems.dtos.directory_dto import (
    CourseProblemBlockDTO,
    ProblemDirectoryFilterDTO,
    ProblemDirectoryPageDTO,
)
from reejudge.modules.problems.dtos.problem_config_dto import (
    ProblemConfigDTO,
    UpdateProblemConfigDTO,
)


class ContestDeadlineResolverPort(Protocol):
    def get_active_contest_end_time(self, problem_id: int) -> datetime | None: ...


class ProblemConfigRepositoryPort(Protocol):
    def get_by_id(self, problem_id: int) -> ProblemConfigDTO | None: ...

    def get_by_usage_key(self, usage_key: str) -> ProblemConfigDTO | None: ...

    def get_or_create_for_usage_key(
        self,
        *,
        usage_key: str,
        course_id: str,
        slug: str,
        title: str = "",
        chapter: str = "",
    ) -> tuple[ProblemConfigDTO, bool]: ...

    def list_by_course(self, course_id: str) -> list[ProblemConfigDTO]: ...

    def count_by_course(self, course_id: str) -> int: ...

    def list_distinct_course_ids(self) -> list[str]: ...

    def search_directory(
        self,
        course_id: str,
        filters: ProblemDirectoryFilterDTO,
    ) -> ProblemDirectoryPageDTO: ...

    def search_directory_for_courses(
        self,
        course_ids: Sequence[str],
        filters: ProblemDirectoryFilterDTO,
    ) -> ProblemDirectoryPageDTO: ...

    def upsert_directory_metadata(
        self,
        block: CourseProblemBlockDTO,
    ) -> tuple[ProblemConfigDTO, bool, bool]: ...

    def update_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
        *,
        rendered_statement: tuple[str, str, str] | None = None,
    ) -> ProblemConfigDTO | None: ...

    def attach_to_bank_problem(
        self,
        problem_id: int,
        bank_problem_id: int,
        *,
        reset_override: bool = True,
    ) -> ProblemConfigDTO | None: ...

    def set_grading_spec_override(
        self,
        problem_id: int,
        grading_spec_id: int | None,
    ) -> ProblemConfigDTO | None: ...

    def set_active_bundle(self, problem_id: int, bundle_id: int) -> None: ...

    def set_active_bundle_for_spec(self, grading_spec_id: int, bundle_id: int) -> None: ...
