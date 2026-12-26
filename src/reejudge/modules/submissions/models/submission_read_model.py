from __future__ import annotations

from django.db import models

from reejudge.core.enums import GradingStatus, LanguageCode
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.submissions.builders.submission_read_model_builder import (
    SubmissionReadModelQuerySet,
)


class SubmissionReadModel(models.Model):
    submission = models.OneToOneField(
        "reejudge.Submission",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="read_model",
    )
    problem_id = models.IntegerField(db_index=True)
    course_id = models.CharField(max_length=255, db_index=True)
    user_id = models.IntegerField(db_index=True)
    username = models.CharField(max_length=150, default="", blank=True, db_index=True)
    problem_title = models.CharField(max_length=255, default="", blank=True, db_index=True)
    problem_slug = models.CharField(max_length=128, default="", blank=True, db_index=True)
    chapter = models.CharField(max_length=255, default="", blank=True, db_index=True)
    subchapter = models.CharField(max_length=255, default="", blank=True, db_index=True)
    language = models.CharField(
        max_length=16,
        choices=[(lang.value, lang.value) for lang in LanguageCode],
    )
    status = models.CharField(
        max_length=24,
        default=GradingStatus.PENDING_ENQUEUE.value,
        db_index=True,
    )
    verdict = models.CharField(max_length=16, null=True, blank=True, db_index=True)
    raw_score = models.FloatField(null=True, blank=True)
    max_time_ms = models.IntegerField(null=True, blank=True)
    max_memory_kb = models.IntegerField(null=True, blank=True)
    is_late = models.BooleanField(default=False)
    is_staff_submission = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(default=utc_now, db_index=True)
    graded_at = models.DateTimeField(null=True, blank=True)

    objects = SubmissionReadModelQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_submission_read_model"
        indexes = [
            models.Index(
                fields=["course_id", "submitted_at", "submission"],
                name="idx_oj_srm_course_time",
            ),
            models.Index(
                fields=["course_id", "problem_id", "submitted_at"],
                name="idx_oj_srm_course_prob_time",
            ),
            models.Index(
                fields=["course_id", "status", "verdict"],
                name="idx_oj_srm_course_stat_verd",
            ),
        ]
