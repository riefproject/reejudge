from __future__ import annotations

from typing import Protocol

from reejudge.modules.problems.dtos.statement_dto import (
    CourseHtmlBlockDTO,
    ResolvedStatementDTO,
)


class StatementStorePort(Protocol):
    """Port for reading and toggling visibility of Open edX HTML statement XBlocks."""

    def list_course_html_blocks(
        self,
        course_id: str,
        *,
        problem_usage_key: str | None = None,
    ) -> list[CourseHtmlBlockDTO]: ...

    def get_html_block(self, usage_key: str) -> ResolvedStatementDTO | None: ...

    def set_staff_only_visibility(
        self,
        usage_key: str,
        *,
        visible_to_staff_only: bool,
        actor_user_id: int,
    ) -> bool: ...
