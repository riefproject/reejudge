from __future__ import annotations

from django.db import models

from reejudge.modules.contests.builders.contest_builder import ContestProblemQuerySet


class ContestProblem(models.Model):
    contest = models.ForeignKey(
        "reejudge.Contest",
        on_delete=models.CASCADE,
        related_name="contest_problems",
    )
    problem = models.ForeignKey(
        "reejudge.ProblemConfig",
        on_delete=models.CASCADE,
        related_name="contest_entries",
    )
    alias = models.CharField(max_length=16)
    sort_order = models.IntegerField(default=0)

    objects = ContestProblemQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_contest_problem"
        constraints = [
            models.UniqueConstraint(
                fields=["contest", "problem"],
                name="uq_oj_contest_problem",
            ),
            models.UniqueConstraint(
                fields=["contest", "alias"],
                name="uq_oj_contest_alias",
            ),
        ]
