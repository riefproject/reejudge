from __future__ import annotations

from datetime import datetime
from typing import Self

from django.db import models

from reejudge.core.enums import GradingStatus


class CustomRunQuerySet(models.QuerySet):
    def for_problem_and_user(self, problem_id: int, user_id: int) -> Self:
        return self.filter(problem_id=problem_id, user_id=user_id)

    def older_than(self, cutoff_dt: datetime) -> Self:
        return self.filter(created_at__lt=cutoff_dt)

    def pending_enqueue_stale(self, cutoff_dt: datetime) -> Self:
        return self.filter(
            status=GradingStatus.PENDING_ENQUEUE.value,
            created_at__lt=cutoff_dt,
        )
