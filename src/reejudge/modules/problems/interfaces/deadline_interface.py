from __future__ import annotations

from datetime import datetime
from typing import Protocol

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
    ) -> tuple[ProblemConfigDTO, bool]: ...

    def list_by_course(self, course_id: str) -> list[ProblemConfigDTO]: ...

    def get_by_course_and_statement_usage_key(
        self,
        course_id: str,
        statement_usage_key: str,
    ) -> ProblemConfigDTO | None: ...

    def update_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
    ) -> ProblemConfigDTO | None: ...

    def set_active_bundle(self, problem_id: int, bundle_id: int) -> None: ...
