from __future__ import annotations

from typing import Self

from django.db import models, transaction
from django.db.models import Count, F, Q

_BANK_PROBLEM_KWARG_KEYS = frozenset(
    {
        "active_bundle",
        "active_bundle_id",
        "grading_type",
        "scoring_style",
        "checker_type",
        "float_epsilon",
        "time_limit_ms",
        "memory_limit_kb",
        "allowed_languages",
        "starter_code",
        "statement_format",
        "statement_source",
        "statement_html",
        "owner_user_id",
        "visibility",
    }
)


def _split_placement_and_bank_kwargs(
    kwargs: dict[str, object],
) -> tuple[dict[str, object], dict[str, object]]:
    placement_kwargs: dict[str, object] = {}
    bank_kwargs: dict[str, object] = {}

    for key, value in kwargs.items():
        if key in _BANK_PROBLEM_KWARG_KEYS:
            bank_kwargs[key] = value
        else:
            placement_kwargs[key] = value
    return placement_kwargs, bank_kwargs


class ProblemConfigQuerySet(models.QuerySet):
    def for_course(self, course_id: str) -> Self:
        return self.filter(course_id=course_id)

    def by_usage_key(self, usage_key: str) -> Self:
        return self.filter(usage_key=usage_key)

    def with_active_bundle(self) -> Self:
        return self.with_resolved_relations()

    def with_resolved_relations(self) -> Self:
        return self.select_related(
            "bank_problem",
            "bank_problem__active_bundle",
        ).annotate(
            shared_placement_count=Count("bank_problem__placements", distinct=True),
            effective_active_bundle_id=F("bank_problem__active_bundle_id"),
            effective_grading_type=F("bank_problem__grading_type"),
            effective_scoring_style=F("bank_problem__scoring_style"),
        )

    def lock_for_update(self) -> Self:
        return self.select_for_update()

    def create(self, **kwargs: object) -> object:
        if "bank_problem" not in kwargs and "bank_problem_id" not in kwargs:
            from reejudge.modules.problems.models.bank_problem_model import BankProblem

            placement_kwargs, bank_kwargs = _split_placement_and_bank_kwargs(kwargs)
            raw_slug = str(placement_kwargs.get("slug") or "problem")
            title = str(placement_kwargs.get("title") or raw_slug)
            with transaction.atomic():
                unique_slug = BankProblem.objects.allocate_unique_slug(raw_slug)
                bank = BankProblem.objects.create(
                    slug=unique_slug,
                    title=title,
                    **bank_kwargs,
                )
                placement_kwargs["slug"] = unique_slug
                placement_kwargs["bank_problem"] = bank
                return super().create(**placement_kwargs)
        return super().create(**kwargs)

    def filter_directory(
        self,
        *,
        problem_id: int | None = None,
        exclude_problem_id: int | None = None,
        has_active_bundle: bool | None = None,
        title: str | None = None,
        course: str | None = None,
        chapter: str | None = None,
        subchapter: str | None = None,
        slug: str | None = None,
        search: str | None = None,
    ) -> Self:
        qs = self.with_resolved_relations()
        if problem_id is not None:
            qs = qs.filter(id=problem_id)
        if exclude_problem_id is not None:
            qs = qs.exclude(id=exclude_problem_id)
        if has_active_bundle is not None:
            qs = qs.filter(bank_problem__active_bundle_id__isnull=not has_active_bundle)
        if title:
            qs = qs.filter(Q(title__icontains=title) | Q(bank_problem__title__icontains=title))
        if course:
            qs = qs.filter(course_id__icontains=course)
        if chapter:
            qs = qs.filter(chapter__icontains=chapter)
        if subchapter:
            qs = qs.filter(subchapter__icontains=subchapter)
        if slug:
            qs = qs.filter(Q(slug__icontains=slug) | Q(bank_problem__slug__icontains=slug))
        if search:
            query = (
                Q(title__icontains=search)
                | Q(bank_problem__title__icontains=search)
                | Q(chapter__icontains=search)
                | Q(subchapter__icontains=search)
                | Q(slug__icontains=search)
                | Q(bank_problem__slug__icontains=search)
                | Q(course_id__icontains=search)
                | Q(usage_key__icontains=search)
            )
            if search.isdigit():
                query |= Q(id=int(search)) | Q(bank_problem_id=int(search))
            qs = qs.filter(query)
        return qs
