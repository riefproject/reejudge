from __future__ import annotations

from django.db import models


class GradingTelemetry(models.Model):
    grading_run = models.OneToOneField(
        "reejudge.GradingRun",
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="telemetry",
    )
    enqueued_at_ms = models.BigIntegerField()
    picked_up_at_ms = models.BigIntegerField()
    compile_ms = models.IntegerField()
    execution_ms = models.IntegerField()
    worker_finished_at_ms = models.BigIntegerField()
    persisted_at_ms = models.BigIntegerField()
    worker_id = models.CharField(max_length=128, db_index=True)
    pch_used = models.BooleanField(default=False, db_index=True)

    class Meta:
        app_label = "reejudge"
        db_table = "oj_grading_telemetry"
