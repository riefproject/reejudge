from __future__ import annotations

from datetime import datetime, timedelta

from reejudge.core.constants import DEFAULT_GRADE_SYNC_STALE_SECONDS
from reejudge.core.enums import GradingStatus
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.grading.dtos.grading_result_dto import ReconcileStatsDTO
from reejudge.modules.grading.repositories.grading_run_repository import GradingRunRepository
from reejudge.modules.grading.services.grade_sync_service import GradeSyncService

_TERMINAL_STATUSES: frozenset[str] = frozenset(
    {
        GradingStatus.GRADED.value,
        GradingStatus.SYSTEM_ERROR.value,
        GradingStatus.DEAD_LETTER.value,
    }
)


class GradeSyncReconciler:
    def __init__(
        self,
        *,
        grade_sync_service: GradeSyncService,
        grading_run_repo: GradingRunRepository | None = None,
        stale_seconds: int = DEFAULT_GRADE_SYNC_STALE_SECONDS,
    ) -> None:
        self._grade_sync_service = grade_sync_service
        self._grading_run_repo = grading_run_repo or GradingRunRepository()
        self._stale_seconds = stale_seconds

    def run_once(self, *, now: datetime | None = None) -> ReconcileStatsDTO:
        current = now or utc_now()
        cutoff = current - timedelta(seconds=self._stale_seconds)
        synced = 0
        failed = 0

        for run in self._grading_run_repo.find_pending_or_failed_grade_sync(cutoff):
            if run.status not in _TERMINAL_STATUSES:
                continue
            plan = self._grade_sync_service.build_sync_plan_for_run(run)
            if plan is None:
                continue
            if self._grade_sync_service.sync_grade(plan):
                synced += 1
            else:
                failed += 1

        return ReconcileStatsDTO(synced_count=synced, failed_count=failed)
