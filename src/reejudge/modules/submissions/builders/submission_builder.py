from __future__ import annotations

from collections.abc import Sequence
from typing import Self

from django.db import models

from reejudge.core.enums import GradingStatus

_IN_FLIGHT_STATUSES = (
    GradingStatus.PENDING_ENQUEUE.value,
    GradingStatus.QUEUED.value,
    GradingStatus.RUNNING.value,
)


class SubmissionQuerySet(models.QuerySet):
    def for_problem_and_user(self, problem_id: int, user_id: int) -> Self:
        return self.filter(problem_id=problem_id, user_id=user_id)

    def for_languages(self, languages: Sequence[str]) -> Self:
        return self.filter(language__in=list(languages))

    def for_course(self, course_id: str) -> Self:
        return self.filter(course_id=course_id)

    def official_on_time(self) -> Self:
        return self.filter(is_late=False, is_staff_submission=False)

    def with_latest_run(self) -> Self:
        return self.select_related("latest_grading_run", "problem", "problem__bank_problem")

    def with_source(self) -> Self:
        return self.select_related("source")

    def in_flight_official_for(self, problem_id: int, user_id: int) -> Self:
        return (
            self.for_problem_and_user(problem_id, user_id)
            .official_on_time()
            .filter(latest_grading_run__status__in=_IN_FLIGHT_STATUSES)
        )
