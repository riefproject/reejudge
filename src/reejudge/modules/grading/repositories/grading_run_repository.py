from __future__ import annotations

from datetime import datetime
from typing import Any

from reejudge.core.enums import GradeSyncStatus, GradingStatus, Verdict
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.grading.dtos.grading_result_dto import (
    GradingRunRecordDTO,
    OfficialSubmissionRunDTO,
)
from reejudge.modules.grading.models.grading_run_model import GradingRun


def _to_run_dto(run: GradingRun) -> GradingRunRecordDTO:
    sub = run.submission
    problem = sub.problem
    return GradingRunRecordDTO(
        id=run.id,
        job_id=run.job_id,
        submission_id=run.submission_id,
        problem_id=sub.problem_id,
        course_id=sub.course_id,
        usage_key=problem.usage_key,
        user_id=sub.user_id,
        bundle_id=run.bundle_id,
        run_no=run.run_no,
        trigger_kind=run.trigger_kind,
        priority=run.priority,
        status=run.status,
        broker_msg_id=run.broker_msg_id,
        verdict=run.verdict,
        raw_score=run.raw_score,
        max_time_ms=run.max_time_ms,
        max_memory_kb=run.max_memory_kb,
        grade_sync_status=run.grade_sync_status,
        is_late=sub.is_late,
        is_staff_submission=sub.is_staff_submission,
        created_at=run.created_at,
        graded_at=run.graded_at,
    )


class GradingRunRepository:
    def lock_by_id(self, run_id: int) -> GradingRunRecordDTO | None:
        run = GradingRun.objects.lock_by_id(run_id).first()
        return _to_run_dto(run) if run is not None else None

    def get_by_id(self, run_id: int) -> GradingRunRecordDTO | None:
        run = GradingRun.objects.with_submission_and_problem().filter(id=run_id).first()
        return _to_run_dto(run) if run is not None else None

    def persist_grading_result(
        self,
        *,
        run_id: int,
        status: str,
        verdict: str | None,
        raw_score: float | None,
        max_time_ms: int | None,
        max_memory_kb: int | None,
        details_json: dict[str, Any] | None,
        grade_sync_status: str,
        graded_at: datetime,
    ) -> GradingRunRecordDTO:
        run = GradingRun.objects.lock_by_id(run_id).get()
        run.status = status
        run.verdict = verdict
        run.raw_score = raw_score
        run.max_time_ms = max_time_ms
        run.max_memory_kb = max_memory_kb
        run.details_json = details_json
        run.grade_sync_status = grade_sync_status
        run.graded_at = graded_at
        run.save(
            update_fields=[
                "status",
                "verdict",
                "raw_score",
                "max_time_ms",
                "max_memory_kb",
                "details_json",
                "grade_sync_status",
                "graded_at",
            ]
        )

        _advance_latest_run_if_newer(run)
        return _to_run_dto(run)

    def update_grade_sync_status(self, run_id: int, grade_sync_status: str) -> int:
        return int(GradingRun.objects.filter(id=run_id).update(grade_sync_status=grade_sync_status))

    def mark_queued_if_pending(self, run_id: int, broker_msg_id: str) -> int:
        return int(
            GradingRun.objects.filter(
                id=run_id,
                status=GradingStatus.PENDING_ENQUEUE.value,
            ).update(
                status=GradingStatus.QUEUED.value,
                broker_msg_id=broker_msg_id,
            )
        )

    def mark_system_error_if_pending(self, run_id: int) -> int:
        return int(
            GradingRun.objects.filter(
                id=run_id,
                status=GradingStatus.PENDING_ENQUEUE.value,
            ).update(
                status=GradingStatus.SYSTEM_ERROR.value,
                verdict=Verdict.SE.value,
                grade_sync_status=GradeSyncStatus.NA.value,
                graded_at=utc_now(),
            )
        )

    def list_official_latest_runs(
        self,
        problem_id: int,
        user_id: int,
    ) -> list[OfficialSubmissionRunDTO]:
        runs = GradingRun.objects.official_latest_runs_for(problem_id, user_id)
        return [
            OfficialSubmissionRunDTO(
                submission_id=run.submission_id,
                grading_run_id=run.id,
                submitted_at=run.submission.submitted_at,
                status=run.status,
                verdict=run.verdict,
                raw_score=run.raw_score,
            )
            for run in runs
        ]

    def find_stale_pending_enqueue(
        self,
        cutoff_dt: datetime,
        *,
        limit: int = 100,
    ) -> list[GradingRunRecordDTO]:
        qs = GradingRun.objects.stale_pending_enqueue(cutoff_dt)[:limit]
        return [_to_run_dto(run) for run in qs]

    def find_pending_or_failed_grade_sync(
        self,
        cutoff_dt: datetime,
        *,
        limit: int = 100,
    ) -> list[GradingRunRecordDTO]:
        qs = GradingRun.objects.pending_or_failed_grade_sync(cutoff_dt)[:limit]
        return [_to_run_dto(run) for run in qs]


def _advance_latest_run_if_newer(run: GradingRun) -> None:
    sub = run.submission
    current_latest_id = sub.latest_grading_run_id
    if current_latest_id == run.id:
        return
    if current_latest_id is None:
        sub.latest_grading_run_id = run.id
        sub.save(update_fields=["latest_grading_run"])
        return

    current_run_no = (
        GradingRun.objects.filter(id=current_latest_id).values_list("run_no", flat=True).first()
    )
    if current_run_no is None or run.run_no >= int(current_run_no):
        sub.latest_grading_run_id = run.id
        sub.save(update_fields=["latest_grading_run"])
