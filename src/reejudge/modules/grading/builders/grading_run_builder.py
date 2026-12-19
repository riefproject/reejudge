from __future__ import annotations

from datetime import datetime
from typing import Self

from django.db import models
from django.db.models import F

from reejudge.core.enums import GradeSyncStatus, GradingStatus

_SYNC_RETRY_STATUSES = (
    GradeSyncStatus.PENDING.value,
    GradeSyncStatus.FAILED.value,
)


class GradingRunQuerySet(models.QuerySet):
    def with_submission_and_problem(self) -> Self:
        return self.select_related("submission", "submission__problem", "bundle")

    def lock_by_id(self, run_id: int) -> Self:
        return self.select_for_update().with_submission_and_problem().filter(id=run_id)

    def stale_pending_enqueue(self, cutoff_dt: datetime) -> Self:
        return (
            self.with_submission_and_problem()
            .filter(
                status=GradingStatus.PENDING_ENQUEUE.value,
                created_at__lt=cutoff_dt,
            )
            .order_by("created_at", "id")
        )

    def pending_or_failed_grade_sync(self, cutoff_dt: datetime) -> Self:
        return (
            self.with_submission_and_problem()
            .filter(
                grade_sync_status__in=_SYNC_RETRY_STATUSES,
                created_at__lt=cutoff_dt,
            )
            .order_by("created_at", "id")
        )

    def official_latest_runs_for(self, problem_id: int, user_id: int) -> Self:
        return (
            self.select_related("submission")
            .filter(
                submission__problem_id=problem_id,
                submission__user_id=user_id,
                submission__is_late=False,
                submission__is_staff_submission=False,
                id=F("submission__latest_grading_run_id"),
            )
            .order_by("submission__submitted_at", "submission__id")
        )
