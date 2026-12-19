from __future__ import annotations

from django.db import models

from reejudge.core.enums import LanguageCode
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.submissions.builders.submission_builder import SubmissionQuerySet


class Submission(models.Model):
    problem = models.ForeignKey(
        "reejudge.ProblemConfig",
        on_delete=models.CASCADE,
        related_name="submissions",
    )
    course_id = models.CharField(max_length=255, db_index=True)
    user_id = models.IntegerField()
    language = models.CharField(
        max_length=16,
        choices=[(lang.value, lang.value) for lang in LanguageCode],
    )
    is_late = models.BooleanField(default=False)
    is_staff_submission = models.BooleanField(default=False)
    latest_grading_run = models.ForeignKey(
        "reejudge.GradingRun",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    submitted_at = models.DateTimeField(default=utc_now)

    objects = SubmissionQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_submission"
        indexes = [
            models.Index(
                fields=["problem", "user_id", "submitted_at", "id"],
                name="idx_oj_sub_prob_user_time",
            ),
            models.Index(
                fields=["course_id", "submitted_at"],
                name="idx_oj_sub_course_time",
            ),
            models.Index(
                fields=["course_id", "user_id", "submitted_at"],
                name="idx_oj_sub_course_user_time",
            ),
        ]
