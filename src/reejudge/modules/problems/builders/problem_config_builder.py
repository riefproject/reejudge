from __future__ import annotations

from typing import Self

from django.db import models, transaction
from django.db.models import Case, CharField, Count, F, IntegerField, Q, When

_GRADING_SPEC_KWARG_KEYS = frozenset(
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
    }
)


def _split_bank_and_spec_kwargs(
    kwargs: dict[str, object],
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    placement_kwargs: dict[str, object] = {}
    spec_kwargs: dict[str, object] = {}
    bank_kwargs: dict[str, object] = {}

    for key, value in kwargs.items():
        if key in _GRADING_SPEC_KWARG_KEYS:
            spec_kwargs[key] = value
        elif key in {
            "statement_format",
            "statement_source",
            "statement_html",
            "owner_user_id",
            "visibility",
        }:
            bank_kwargs[key] = value
        else:
            placement_kwargs[key] = value
    return placement_kwargs, bank_kwargs, spec_kwargs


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
            "bank_problem__default_grading_spec",
            "bank_problem__default_grading_spec__active_bundle",
            "grading_spec_override",
            "grading_spec_override__active_bundle",
        ).annotate(
            shared_placement_count=Count("bank_problem__placements", distinct=True),
            effective_active_bundle_id=Case(
                When(
                    grading_spec_override_id__isnull=False,
                    then=F("grading_spec_override__active_bundle_id"),
                ),
                default=F("bank_problem__default_grading_spec__active_bundle_id"),
                output_field=IntegerField(),
            ),
            effective_grading_type=Case(
                When(
                    grading_spec_override_id__isnull=False,
                    then=F("grading_spec_override__grading_type"),
                ),
                default=F("bank_problem__default_grading_spec__grading_type"),
                output_field=CharField(),
            ),
            effective_scoring_style=Case(
                When(
                    grading_spec_override_id__isnull=False,
                    then=F("grading_spec_override__scoring_style"),
                ),
                default=F("bank_problem__default_grading_spec__scoring_style"),
                output_field=CharField(),
            ),
        )

    def lock_for_update(self) -> Self:
        return self.select_for_update()

    def create(self, **kwargs: object) -> object:
        if "bank_problem" not in kwargs and "bank_problem_id" not in kwargs:
            from reejudge.modules.problems.models.bank_problem_model import BankProblem
            from reejudge.modules.problems.models.grading_spec_model import GradingSpec

            placement_kwargs, bank_kwargs, spec_kwargs = _split_bank_and_spec_kwargs(kwargs)
            slug = str(placement_kwargs.get("slug") or "problem")
            title = str(placement_kwargs.get("title") or slug)
            with transaction.atomic():
                spec = GradingSpec.objects.create(**spec_kwargs)
                bank = BankProblem.objects.create(
                    slug=slug,
                    title=title,
                    default_grading_spec=spec,
                    **bank_kwargs,
                )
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
        slug: str | None = None,
        search: str | None = None,
    ) -> Self:
        qs = self.with_resolved_relations()
        if problem_id is not None:
            qs = qs.filter(id=problem_id)
        if exclude_problem_id is not None:
            qs = qs.exclude(id=exclude_problem_id)
        if has_active_bundle is not None:
            qs = qs.filter(effective_active_bundle_id__isnull=not has_active_bundle)
        if title:
            qs = qs.filter(Q(title__icontains=title) | Q(bank_problem__title__icontains=title))
        if course:
            qs = qs.filter(course_id__icontains=course)
        if chapter:
            qs = qs.filter(chapter__icontains=chapter)
        if slug:
            qs = qs.filter(Q(slug__icontains=slug) | Q(bank_problem__slug__icontains=slug))
        if search:
            query = (
                Q(title__icontains=search)
                | Q(bank_problem__title__icontains=search)
                | Q(chapter__icontains=search)
                | Q(slug__icontains=search)
                | Q(bank_problem__slug__icontains=search)
                | Q(course_id__icontains=search)
                | Q(usage_key__icontains=search)
            )
            if search.isdigit():
                query |= Q(id=int(search)) | Q(bank_problem_id=int(search))
            qs = qs.filter(query)
        return qs
