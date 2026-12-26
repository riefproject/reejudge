from __future__ import annotations

from django.db import models

from reejudge.core.enums import (
    GradingPolicy,
    ProblemMode,
    ShowCorrectness,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.problems.builders.problem_config_builder import ProblemConfigQuerySet
from reejudge.modules.problems.models.bank_problem_model import default_allowed_languages


class ProblemConfig(models.Model):
    usage_key = models.CharField(max_length=255, unique=True)
    course_id = models.CharField(max_length=255, db_index=True)
    slug = models.CharField(max_length=128, db_index=True)
    title = models.CharField(max_length=255, default="", blank=True, db_index=True)
    chapter = models.CharField(max_length=255, default="", blank=True, db_index=True)
    subchapter = models.CharField(max_length=255, default="", blank=True, db_index=True)
    bank_problem = models.ForeignKey(
        "reejudge.BankProblem",
        on_delete=models.PROTECT,
        related_name="placements",
    )
    mode = models.CharField(
        max_length=16,
        choices=[(m.value, m.value) for m in ProblemMode],
        default=ProblemMode.PRACTICE.value,
    )
    grading_policy = models.CharField(
        max_length=24,
        choices=[(p.value, p.value) for p in GradingPolicy],
        default=GradingPolicy.BEST_SCORE.value,
    )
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
    is_setup_completed = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=utc_now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProblemConfigQuerySet.as_manager()

    @property
    def active_bundle_id(self) -> int | None:
        return self.bank_problem.active_bundle_id

    @property
    def grading_type(self) -> str:
        return self.bank_problem.grading_type

    @property
    def scoring_style(self) -> str:
        return self.bank_problem.scoring_style

    @property
    def checker_type(self) -> str:
        return self.bank_problem.checker_type

    @property
    def float_epsilon(self) -> float | None:
        return self.bank_problem.float_epsilon

    @property
    def time_limit_ms(self) -> int:
        return self.bank_problem.time_limit_ms

    @property
    def memory_limit_kb(self) -> int:
        return self.bank_problem.memory_limit_kb

    @property
    def allowed_languages(self) -> list[str]:
        return list(self.bank_problem.allowed_languages)

    @property
    def starter_code(self) -> dict[str, str]:
        return dict(self.bank_problem.starter_code or {})

    class Meta:
        app_label = "reejudge"
        db_table = "oj_problem_config"


__all__ = ["ProblemConfig", "default_allowed_languages"]
