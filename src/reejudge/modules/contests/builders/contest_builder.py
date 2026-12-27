from __future__ import annotations

from typing import Self

from django.db import models


class ContestQuerySet(models.QuerySet):
    def for_course(self, course_id: str) -> Self:
        return self.filter(course_id=course_id)

    def active_only(self) -> Self:
        return self.filter(is_active=True)

    def with_problems(self) -> Self:
        return self.prefetch_related("contest_problems__problem__bank_problem")


class ContestProblemQuerySet(models.QuerySet):
    def for_contest(self, contest_id: int) -> Self:
        return (
            self.select_related("problem")
            .filter(contest_id=contest_id)
            .order_by("sort_order", "alias", "id")
        )

    def for_problem(self, problem_id: int) -> Self:
        return self.select_related("contest").filter(problem_id=problem_id)
