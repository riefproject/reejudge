from __future__ import annotations

from django.db import models

from reejudge.core.enums import GradingStatus, LanguageCode
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.submissions.builders.custom_run_builder import CustomRunQuerySet


class CustomRun(models.Model):
    job_id = models.CharField(max_length=36, unique=True)
    problem = models.ForeignKey(
        "reejudge.ProblemConfig",
        on_delete=models.CASCADE,
        related_name="custom_runs",
    )
    user_id = models.IntegerField()
    language = models.CharField(
        max_length=16,
        choices=[(lang.value, lang.value) for lang in LanguageCode],
    )
    source_code = models.TextField()
    custom_input = models.TextField(default="", blank=True)
    status = models.CharField(
        max_length=24,
        choices=[(s.value, s.value) for s in GradingStatus],
        default=GradingStatus.PENDING_ENQUEUE.value,
    )
    broker_msg_id = models.CharField(max_length=64, null=True, blank=True)
    verdict = models.CharField(max_length=16, null=True, blank=True)
    time_ms = models.IntegerField(null=True, blank=True)
    memory_kb = models.IntegerField(null=True, blank=True)
    compile_output = models.TextField(default="", blank=True)
    stdout_text = models.TextField(default="", blank=True)
    stderr_text = models.TextField(default="", blank=True)
    created_at = models.DateTimeField(default=utc_now)

    objects = CustomRunQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_custom_run"
        indexes = [
            models.Index(
                fields=["problem", "user_id", "created_at"],
                name="idx_oj_crun_prob_user_time",
            ),
            models.Index(
                fields=["status", "created_at"],
                name="idx_oj_crun_status_time",
            ),
            models.Index(
                fields=["created_at"],
                name="idx_oj_crun_created_at",
            ),
        ]
