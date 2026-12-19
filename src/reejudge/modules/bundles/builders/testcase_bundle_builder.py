from __future__ import annotations

from typing import Self

from django.db import models

from reejudge.core.enums import BundleVerificationStatus


class TestcaseBundleQuerySet(models.QuerySet):
    def for_problem(self, problem_id: int) -> Self:
        return self.filter(problem_id=problem_id)

    def by_problem_and_sha256(self, problem_id: int, sha256: str) -> Self:
        return self.filter(problem_id=problem_id, sha256=sha256.lower())

    def ready_only(self) -> Self:
        return self.filter(verification_status=BundleVerificationStatus.READY.value)
