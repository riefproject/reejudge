from __future__ import annotations

from django.db import models

from reejudge.core.helpers.time_helper import utc_now


class ContestExamSession(models.Model):
    contest = models.ForeignKey(
        "reejudge.Contest",
        on_delete=models.CASCADE,
        related_name="exam_sessions",
    )
    user_id = models.PositiveBigIntegerField(db_index=True)
    started_at = models.DateTimeField(default=utc_now)
    ends_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    tab_violation_count = models.PositiveSmallIntegerField(default=0)
    last_violation_at = models.DateTimeField(null=True, blank=True)
    finish_reason = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(default=utc_now)

    class Meta:
        app_label = "reejudge"
        db_table = "oj_contest_exam_session"
        constraints = [
            models.UniqueConstraint(
                fields=["contest", "user_id"],
                name="uq_oj_contest_exam_session_user",
            ),
        ]
        indexes = [
            models.Index(
                fields=["user_id", "ends_at"],
                name="idx_oj_cexam_user_ends",
            ),
            models.Index(
                fields=["contest", "user_id"],
                name="idx_oj_cexam_contest_user",
            ),
        ]
