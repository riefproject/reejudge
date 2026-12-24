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

    def filter_directory(
        self,
        *,
        problem_id: int | None = None,
        title: str | None = None,
        course: str | None = None,
        chapter: str | None = None,
        slug: str | None = None,
    ) -> Self:
        qs = self
        if problem_id is not None:
            qs = qs.filter(id=problem_id)
        if title:
            qs = qs.filter(title__icontains=title)
        if course:
            qs = qs.filter(course_id__icontains=course)
        if chapter:
            qs = qs.filter(chapter__icontains=chapter)
        if slug:
            qs = qs.filter(slug__icontains=slug)
        return qs
