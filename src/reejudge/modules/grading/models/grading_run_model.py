from __future__ import annotations

from django.db import models

from reejudge.core.enums import (
    GradeSyncStatus,
    GradingStatus,
    JobPriority,
    TriggerKind,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.grading.builders.grading_run_builder import GradingRunQuerySet


class GradingRun(models.Model):
    job_id = models.CharField(max_length=36, unique=True)
    submission = models.ForeignKey(
        "reejudge.Submission",
        on_delete=models.CASCADE,
        related_name="grading_runs",
    )
    bundle = models.ForeignKey(
        "reejudge.TestcaseBundle",
        on_delete=models.PROTECT,
        related_name="grading_runs",
    )
    run_no = models.IntegerField(default=1)
    trigger_kind = models.CharField(
        max_length=16,
        choices=[(k.value, k.value) for k in TriggerKind],
        default=TriggerKind.INITIAL.value,
    )
    priority = models.CharField(
        max_length=16,
        choices=[(p.value, p.value) for p in JobPriority],
        default=JobPriority.NORMAL.value,
    )
    status = models.CharField(
        max_length=24,
        choices=[(s.value, s.value) for s in GradingStatus],
        default=GradingStatus.PENDING_ENQUEUE.value,
    )
    broker_msg_id = models.CharField(max_length=64, null=True, blank=True)
    verdict = models.CharField(
        max_length=16,
        choices=[(v.value, v.value) for v in Verdict],
        null=True,
        blank=True,
    )
    raw_score = models.FloatField(null=True, blank=True)
    max_time_ms = models.IntegerField(null=True, blank=True)
    max_memory_kb = models.IntegerField(null=True, blank=True)
    grade_sync_status = models.CharField(
        max_length=16,
        choices=[(s.value, s.value) for s in GradeSyncStatus],
        default=GradeSyncStatus.NA.value,
    )
    details_json = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(default=utc_now)
    graded_at = models.DateTimeField(null=True, blank=True)

    objects = GradingRunQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_grading_run"
        constraints = [
            models.UniqueConstraint(
                fields=["submission", "run_no"],
                name="uq_oj_run_submission_run_no",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="idx_oj_run_status_time",
            ),
            models.Index(
                fields=["grade_sync_status", "created_at"],
                name="idx_oj_run_sync_time",
            ),
        ]
