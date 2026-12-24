from __future__ import annotations

from django.db import models

from reejudge.core.enums import (
    CheckerType,
    GradingPolicy,
    LanguageCode,
    ProblemGradingType,
    ProblemMode,
    ScoringStyle,
    ShowCorrectness,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.problems.builders.problem_config_builder import ProblemConfigQuerySet


def default_allowed_languages() -> list[str]:
    return [LanguageCode.C.value, LanguageCode.CPP20.value, LanguageCode.PY312.value]


class ProblemConfig(models.Model):
    usage_key = models.CharField(max_length=255, unique=True)
    course_id = models.CharField(max_length=255, db_index=True)
    slug = models.CharField(max_length=128, db_index=True)
    title = models.CharField(max_length=255, default="", blank=True, db_index=True)
    chapter = models.CharField(max_length=255, default="", blank=True, db_index=True)
    statement_usage_key = models.CharField(max_length=255, null=True, blank=True)
    active_bundle = models.ForeignKey(
        "reejudge.TestcaseBundle",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    mode = models.CharField(
        max_length=16,
        choices=[(m.value, m.value) for m in ProblemMode],
        default=ProblemMode.PRACTICE.value,
    )
    grading_type = models.CharField(
        max_length=16,
        choices=[(t.value, t.value) for t in ProblemGradingType],
        default=ProblemGradingType.BATCH.value,
    )
    scoring_style = models.CharField(
        max_length=16,
        choices=[(s.value, s.value) for s in ScoringStyle],
        default=ScoringStyle.IOI.value,
    )
    grading_policy = models.CharField(
        max_length=24,
        choices=[(p.value, p.value) for p in GradingPolicy],
        default=GradingPolicy.BEST_SCORE.value,
    )
    checker_type = models.CharField(
        max_length=24,
        choices=[(c.value, c.value) for c in CheckerType],
        default=CheckerType.DIFF.value,
    )
    float_epsilon = models.FloatField(null=True, blank=True)
    time_limit_ms = models.IntegerField(default=2000)
    memory_limit_kb = models.IntegerField(default=262144)
    allowed_languages = models.JSONField(default=default_allowed_languages)
    starter_code = models.JSONField(default=dict, blank=True)
    max_score = models.FloatField(default=100.0)
    completion_threshold = models.FloatField(default=0.60)
    max_attempts = models.IntegerField(null=True, blank=True)
    allow_custom_run = models.BooleanField(default=True)
    show_correctness = models.CharField(
        max_length=16,
        choices=[(s.value, s.value) for s in ShowCorrectness],
        default=ShowCorrectness.ALWAYS.value,
    )
    due_date = models.DateTimeField(null=True, blank=True)
    reject_late_submissions = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=utc_now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProblemConfigQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_problem_config"
        constraints = [
            models.UniqueConstraint(
                fields=("course_id", "statement_usage_key"),
                name="uq_oj_problem_course_statement_key",
            ),
        ]
