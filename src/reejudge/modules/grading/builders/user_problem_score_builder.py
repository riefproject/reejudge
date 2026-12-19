from __future__ import annotations

from typing import Self

from django.db import models


class UserProblemScoreQuerySet(models.QuerySet):
    def for_problem_and_user(self, problem_id: int, user_id: int) -> Self:
        return self.filter(problem_id=problem_id, user_id=user_id)

    def lock_for_problem_and_user(self, problem_id: int, user_id: int) -> Self:
        return self.select_for_update().for_problem_and_user(problem_id, user_id)
