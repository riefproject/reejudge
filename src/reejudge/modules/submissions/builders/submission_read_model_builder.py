from __future__ import annotations

from typing import Self

from django.db import models
from django.db.models import Q


class SubmissionReadModelQuerySet(models.QuerySet):
    def for_course(self, course_id: str) -> Self:
        return self.filter(course_id=course_id)

    def filter_admin(
        self,
        *,
        problem_id: int | None = None,
        user_id: int | None = None,
        status: str | None = None,
        verdict: str | None = None,
        title: str | None = None,
        course: str | None = None,
        chapter: str | None = None,
        subchapter: str | None = None,
        slug: str | None = None,
        username: str | None = None,
        search: str | None = None,
    ) -> Self:
        qs = self
        if problem_id is not None:
            qs = qs.filter(problem_id=problem_id)
        if user_id is not None:
            qs = qs.filter(user_id=user_id)
        if status:
            qs = qs.filter(status=status)
        if verdict:
            qs = qs.filter(verdict=verdict)
        if title:
            qs = qs.filter(problem_title__icontains=title)
        if course:
            qs = qs.filter(course_id__icontains=course)
        if chapter:
            qs = qs.filter(chapter__icontains=chapter)
        if subchapter:
            qs = qs.filter(subchapter__icontains=subchapter)
        if slug:
            qs = qs.filter(problem_slug__icontains=slug)
        if username:
            qs = qs.filter(username__icontains=username)
        if search:
            query = (
                Q(username__icontains=search)
                | Q(problem_title__icontains=search)
                | Q(problem_slug__icontains=search)
                | Q(chapter__icontains=search)
                | Q(subchapter__icontains=search)
                | Q(course_id__icontains=search)
                | Q(language__icontains=search)
                | Q(status__icontains=search)
                | Q(verdict__icontains=search)
            )
            if search.isdigit():
                numeric = int(search)
                query |= Q(submission_id=numeric) | Q(problem_id=numeric) | Q(user_id=numeric)
            qs = qs.filter(query)
        return qs
