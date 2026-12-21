from __future__ import annotations

from django.db import models

from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.contests.builders.contest_v2_builder import ContestClarificationQuerySet


class ContestClarification(models.Model):
    contest = models.ForeignKey(
        "reejudge.Contest",
        on_delete=models.CASCADE,
        related_name="clarifications",
    )
    problem = models.ForeignKey(
        "reejudge.ProblemConfig",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contest_clarifications",
    )
    author_user_id = models.PositiveBigIntegerField(db_index=True)
    question = models.TextField()
    answer = models.TextField(blank=True, default="")
    is_broadcast = models.BooleanField(default=False)
    answered_by_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=utc_now)

    objects = ContestClarificationQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_contest_clarification"
        indexes = [
            models.Index(
                fields=["contest", "is_broadcast", "created_at"],
                name="idx_oj_cclar_contest_bc",
            ),
            models.Index(
                fields=["contest", "author_user_id", "created_at"],
                name="idx_oj_cclar_contest_author",
            ),
        ]
