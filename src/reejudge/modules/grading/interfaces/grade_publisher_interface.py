from __future__ import annotations

from typing import Protocol

from reejudge.modules.grading.dtos.grading_result_dto import GradePublishPayloadDTO


class GradeSyncTargetNotFoundError(Exception):
    """Raised when the host gradebook target (block or user) permanently does not exist."""


class GradePublisherPort(Protocol):
    def publish_score(self, payload: GradePublishPayloadDTO) -> None: ...

    def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None: ...


class ContestLookupPort(Protocol):
    def list_contest_ids_for_problem(self, problem_id: int) -> list[int]: ...


class NoOpGradePublisher:
    """Explicit no-op GradePublisherPort for standalone hosts without an LMS gradebook."""

    def publish_score(self, payload: GradePublishPayloadDTO) -> None:
        del payload

    def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None:
        del user_id, course_id, usage_key


class InMemoryGradePublisher:
    def __init__(self) -> None:
        self.published_scores: list[GradePublishPayloadDTO] = []
        self.emitted_completions: list[tuple[int, str, str]] = []
        self.fail_next_publish_count: int = 0
        self.fail_next_completion_count: int = 0

    def publish_score(self, payload: GradePublishPayloadDTO) -> None:
        if self.fail_next_publish_count > 0:
            self.fail_next_publish_count -= 1
            raise RuntimeError("Transient publish_score failure")
        self.published_scores.append(payload)

    def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None:
        if self.fail_next_completion_count > 0:
            self.fail_next_completion_count -= 1
            raise RuntimeError("Transient emit_completion failure")
        self.emitted_completions.append((user_id, course_id, usage_key))
