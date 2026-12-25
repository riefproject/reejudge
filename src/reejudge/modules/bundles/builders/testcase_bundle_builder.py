from __future__ import annotations

from typing import Self

from django.db import models

from reejudge.core.enums import BundleVerificationStatus


class TestcaseBundleQuerySet(models.QuerySet):
    def for_bank_problem(self, bank_problem_id: int) -> Self:
        return self.filter(bank_problem_id=bank_problem_id)

    def by_bank_problem_and_sha256(self, bank_problem_id: int, sha256: str) -> Self:
        return self.filter(bank_problem_id=bank_problem_id, sha256=sha256.lower())

    def for_problem(self, problem_id: int) -> Self:
        return self.filter(bank_problem__placements__id=problem_id).distinct()

    def by_problem_and_sha256(self, problem_id: int, sha256: str) -> Self:
        return self.for_problem(problem_id).filter(sha256=sha256.lower())

    def ready_only(self) -> Self:
        return self.filter(verification_status=BundleVerificationStatus.READY.value)

    def create(self, **kwargs: object) -> object:
        if "bank_problem" not in kwargs and "bank_problem_id" not in kwargs:
            problem = kwargs.pop("problem", None)
            problem_id = kwargs.pop("problem_id", None)
            if problem is not None:
                kwargs["bank_problem_id"] = problem.bank_problem_id
            elif problem_id is not None:
                from reejudge.modules.problems.models.problem_config_model import ProblemConfig

                placement = ProblemConfig.objects.filter(id=problem_id).first()
                if placement is not None:
                    kwargs["bank_problem_id"] = placement.bank_problem_id
        else:
            kwargs.pop("problem", None)
            kwargs.pop("problem_id", None)
        return super().create(**kwargs)
