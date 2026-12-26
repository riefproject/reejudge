from __future__ import annotations

from typing import Protocol

from reejudge.modules.problems.dtos.directory_dto import CourseProblemBlockDTO


class ProblemDirectoryStorePort(Protocol):
    """Port for discovering Reejudge XBlock problem metadata from Open edX modulestore."""

    def list_course_problem_blocks(self, course_id: str) -> list[CourseProblemBlockDTO]: ...

    def get_problem_block_metadata(self, usage_key: str) -> CourseProblemBlockDTO | None: ...


class ProblemMetadataSyncPort(Protocol):
    """Port for propagating denormalized problem metadata changes to downstream read models."""

    def sync_problem_metadata(
        self,
        problem_id: int,
        *,
        course_id: str,
        problem_title: str,
        problem_slug: str,
        chapter: str,
        subchapter: str = "",
    ) -> int: ...
