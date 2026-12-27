from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from reejudge.modules.submissions.dtos.editor_state_dto import LatestLanguageSubmissionDTO
from reejudge.modules.submissions.dtos.submission_dto import (
    CustomRunOutputDTO,
    CustomRunStatusDTO,
    RejudgeResultDTO,
    SubmissionRecordDTO,
    SubmitCodeOutputDTO,
    UserScoreSnapshotDTO,
)


class SubmissionRepositoryPort(Protocol):
    def create_official_submission_with_run(
        self,
        *,
        problem_id: int,
        course_id: str,
        user_id: int,
        language: str,
        source_code: str,
        source_size_bytes: int,
        source_sha256: str,
        bundle_id: int,
        job_id: str,
        priority: str,
        is_late: bool,
        is_staff_submission: bool,
        submitted_at: datetime,
    ) -> SubmitCodeOutputDTO: ...

    def mark_run_queued_if_pending(self, grading_run_id: int, broker_msg_id: str) -> int: ...

    def create_rejudge_run(
        self,
        *,
        submission_id: int,
        bundle_id: int,
        job_id: str,
        priority: str,
    ) -> RejudgeResultDTO: ...

    def count_in_flight_official(self, problem_id: int, user_id: int) -> int: ...

    def get_submission_with_latest_run(
        self,
        submission_id: int,
        *,
        include_source: bool = False,
    ) -> SubmissionRecordDTO | None: ...

    def list_for_problem_user(
        self,
        problem_id: int,
        user_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
        order_by: tuple[str, ...] | None = None,
    ) -> list[SubmissionRecordDTO]: ...

    def list_for_course_user(
        self,
        course_id: str,
        user_id: int,
        *,
        problem_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
        order_by: tuple[str, ...] | None = None,
    ) -> list[SubmissionRecordDTO]: ...

    def list_for_course_admin(
        self,
        course_id: str,
        *,
        problem_id: int | None = None,
        user_id: int | None = None,
        status: str | None = None,
        verdict: str | None = None,
        include_source: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SubmissionRecordDTO]: ...

    def list_ids_for_problem(self, problem_id: int) -> list[int]: ...

    def find_latest_with_source_per_language(
        self,
        problem_id: int,
        user_id: int,
        allowed_languages: Sequence[str],
        *,
        since: datetime | None = None,
    ) -> dict[str, LatestLanguageSubmissionDTO]: ...

    def lock_or_create_user_score(
        self,
        problem_id: int,
        user_id: int,
        *,
        max_score: float = 100.0,
    ) -> UserScoreSnapshotDTO: ...


class CustomRunRepositoryPort(Protocol):
    def create_custom_run(
        self,
        *,
        job_id: str,
        problem_id: int,
        user_id: int,
        language: str,
        source_code: str,
        custom_input: str,
    ) -> CustomRunOutputDTO: ...

    def mark_queued_if_pending(self, custom_run_id: int, broker_msg_id: str) -> int: ...

    def get_by_id(self, custom_run_id: int) -> CustomRunStatusDTO | None: ...

    def delete_older_than(self, cutoff_dt: datetime) -> int: ...

    def delete_by_id(self, custom_run_id: int) -> bool: ...
