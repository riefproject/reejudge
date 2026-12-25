from __future__ import annotations

from django.db import models

from reejudge.core.enums import BankProblemVisibility, StatementFormat
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.problems.builders.bank_problem_builder import BankProblemQuerySet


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
    default_grading_spec = models.OneToOneField(
        "reejudge.GradingSpec",
        on_delete=models.PROTECT,
        related_name="default_for_bank_problem",
    )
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
