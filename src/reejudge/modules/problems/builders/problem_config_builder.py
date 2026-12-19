from __future__ import annotations

from typing import Self

from django.db import models


class ProblemConfigQuerySet(models.QuerySet):
    def for_course(self, course_id: str) -> Self:
        return self.filter(course_id=course_id)

    def by_usage_key(self, usage_key: str) -> Self:
        return self.filter(usage_key=usage_key)

    def with_active_bundle(self) -> Self:
        return self.select_related("active_bundle")

    def lock_for_update(self) -> Self:
        return self.select_for_update()
