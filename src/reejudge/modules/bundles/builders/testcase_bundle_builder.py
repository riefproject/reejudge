from __future__ import annotations

from typing import Self

from django.db import models
from django.db.models import Q

from reejudge.core.enums import BundleVerificationStatus


class TestcaseBundleQuerySet(models.QuerySet):
    def for_grading_spec(self, grading_spec_id: int) -> Self:
        return self.filter(grading_spec_id=grading_spec_id)

    def by_grading_spec_and_sha256(self, grading_spec_id: int, sha256: str) -> Self:
        return self.filter(grading_spec_id=grading_spec_id, sha256=sha256.lower())

    def for_problem(self, problem_id: int) -> Self:
        return self.filter(
            Q(grading_spec__overriding_placements__id=problem_id)
            | Q(
                grading_spec__default_for_bank_problem__placements__id=problem_id,
                grading_spec__default_for_bank_problem__placements__grading_spec_override_id__isnull=True,
            )
        ).distinct()

    def by_problem_and_sha256(self, problem_id: int, sha256: str) -> Self:
        return self.for_problem(problem_id).filter(sha256=sha256.lower())

    def ready_only(self) -> Self:
        return self.filter(verification_status=BundleVerificationStatus.READY.value)

    def create(self, **kwargs: object) -> object:
        if "grading_spec" not in kwargs and "grading_spec_id" not in kwargs:
            problem = kwargs.pop("problem", None)
            problem_id = kwargs.pop("problem_id", None)
            if problem is not None:
                kwargs["grading_spec"] = problem.effective_grading_spec
            elif problem_id is not None:
                from reejudge.modules.problems.models.problem_config_model import ProblemConfig

                placement = (
                    ProblemConfig.objects.select_related(
                        "bank_problem__default_grading_spec",
                        "grading_spec_override",
                    )
                    .filter(id=problem_id)
                    .first()
                )
                if placement is not None:
                    kwargs["grading_spec"] = placement.effective_grading_spec
        else:
            kwargs.pop("problem", None)
            kwargs.pop("problem_id", None)
        return super().create(**kwargs)
