from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from reejudge.core.interfaces.contest_context_interface import (
    ActiveExamBankLockDTO,
    ActiveExamSessionDTO,
    ExamWindowBlockDTO,
)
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

    def get_effective_allowed_languages(
        self,
        problem_id: int,
        *,
        user_id: int | None = None,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> tuple[str, ...] | None: ...

    def get_effective_allow_custom_run(
        self,
        problem_id: int,
        *,
        user_id: int | None = None,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> bool | None: ...

    def get_exam_window_block(
        self,
        problem_id: int,
        *,
        contest_id: int | None = None,
        user_id: int | None = None,
        now: datetime | None = None,
    ) -> ExamWindowBlockDTO | None: ...

    def list_active_exam_bank_locks(
        self,
        *,
        now: datetime | None = None,
    ) -> list[ActiveExamBankLockDTO]: ...

    def get_active_exam_session(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None: ...

    def activate_or_get_exam_session(
        self,
        user_id: int,
        problem_id: int,
        *,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None: ...

    def activate_exam_session_for_subsection(
        self,
        user_id: int,
        subsection_usage_key: str,
        *,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None: ...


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
        subchapter: str = "",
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
    ) -> ProblemConfigDTO | None: ...

    def set_active_bundle(self, problem_id: int, bundle_id: int) -> None: ...

    def set_active_bundle_for_bank(self, bank_problem_id: int, bundle_id: int) -> None: ...
