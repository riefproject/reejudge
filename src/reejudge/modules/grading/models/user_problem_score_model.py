from __future__ import annotations

from django.db import models

from reejudge.modules.grading.builders.user_problem_score_builder import (
    UserProblemScoreQuerySet,
)


class UserProblemScore(models.Model):
    problem = models.ForeignKey(
        "reejudge.ProblemConfig",
        on_delete=models.CASCADE,
        related_name="user_scores",
    )
    user_id = models.IntegerField()
    effective_submission = models.ForeignKey(
        "reejudge.Submission",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    effective_grading_run = models.ForeignKey(
        "reejudge.GradingRun",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    effective_score = models.FloatField(default=0.0)
    max_score = models.FloatField(default=100.0)
    official_attempt_count = models.IntegerField(default=0)
    icpc_wrong_before_ac = models.IntegerField(default=0)
    first_ac_at = models.DateTimeField(null=True, blank=True)
    last_affecting_at = models.DateTimeField(null=True, blank=True)
    completion_emitted = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserProblemScoreQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_user_problem_score"
        constraints = [
            models.UniqueConstraint(
                fields=["problem", "user_id"],
                name="uq_oj_score_problem_user",
            ),
        ]
