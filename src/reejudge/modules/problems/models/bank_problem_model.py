from __future__ import annotations

from django.db import models

from reejudge.core.enums import (
    BankProblemVisibility,
    CheckerType,
    LanguageCode,
    ProblemGradingType,
    ScoringStyle,
    StatementFormat,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.problems.builders.bank_problem_builder import BankProblemQuerySet


def default_allowed_languages() -> list[str]:
    return [LanguageCode.C.value, LanguageCode.CPP20.value, LanguageCode.PY312.value]


class BankProblem(models.Model):
    slug = models.CharField(max_length=128, db_index=True)
    title = models.CharField(max_length=255, db_index=True)
    statement_format = models.CharField(
        max_length=16,
        choices=[(fmt.value, fmt.value) for fmt in StatementFormat],
        default=StatementFormat.MARKDOWN.value,
    )
    statement_source = models.TextField(default="", blank=True)
    statement_html = models.TextField(default="", blank=True)
    active_bundle = models.ForeignKey(
        "reejudge.TestcaseBundle",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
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
    forked_from = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="forks",
    )
    owner_user_id = models.IntegerField(default=0, db_index=True)
    visibility = models.CharField(
        max_length=24,
        choices=[(v.value, v.value) for v in BankProblemVisibility],
        default=BankProblemVisibility.SHARED_STAFF.value,
        db_index=True,
    )
    created_at = models.DateTimeField(default=utc_now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = BankProblemQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_bank_problem"


__all__ = ["BankProblem", "default_allowed_languages"]
