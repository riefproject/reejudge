from __future__ import annotations

from django.db import models

from reejudge.core.enums import ScoreboardVisibility, ScoringStyle
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.contests.builders.contest_builder import ContestQuerySet


class Contest(models.Model):
    course_id = models.CharField(max_length=255, db_index=True)
    title = models.CharField(max_length=255)
    style = models.CharField(
        max_length=16,
        choices=[(s.value, s.value) for s in ScoringStyle],
        default=ScoringStyle.ICPC.value,
    )
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    freeze_time = models.DateTimeField(null=True, blank=True)
    unfrozen_at = models.DateTimeField(null=True, blank=True)
    wrong_submission_penalty_minutes = models.IntegerField(default=20)
    allow_virtual = models.BooleanField(default=False)
    allowed_languages = models.JSONField(default=list, blank=True)
    bound_subsection_usage_key = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        unique=True,
    )
    enforce_exam_window = models.BooleanField(default=False)
    isolate_exam_session = models.BooleanField(default=False)
    strict_tab_focus = models.BooleanField(default=False)
    max_tab_switches = models.PositiveSmallIntegerField(default=3)
    tab_switch_grace_seconds = models.PositiveSmallIntegerField(default=5)
    allow_custom_run_override = models.BooleanField(null=True, blank=True, default=None)
    scoreboard_visibility = models.CharField(
        max_length=16,
        choices=[(v.value, v.value) for v in ScoreboardVisibility],
        default=ScoreboardVisibility.PUBLIC.value,
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=utc_now)

    objects = ContestQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_contest"
        indexes = [
            models.Index(
                fields=["course_id", "is_active"],
                name="idx_oj_contest_course_active",
            ),
        ]
