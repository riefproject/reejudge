from __future__ import annotations

from typing import Self

from django.db import models
from django.db.models import Count, Q

from reejudge.core.enums import BankProblemVisibility


class BankProblemQuerySet(models.QuerySet):
    def with_default_spec(self) -> Self:
        return self.select_related("default_grading_spec", "default_grading_spec__active_bundle")

    def with_placement_counts(self) -> Self:
        return self.annotate(placement_count=Count("placements", distinct=True))

    def visible_to_staff(
        self,
        *,
        user_id: int,
        is_global_staff: bool,
        staff_course_ids: set[str],
    ) -> Self:
        if is_global_staff:
            return self
        query = Q(owner_user_id=user_id)
        if staff_course_ids:
            query |= Q(visibility=BankProblemVisibility.SHARED_STAFF.value)
            query |= Q(placements__course_id__in=staff_course_ids)
        return self.filter(query).distinct()

    def filter_bank(
        self,
        *,
        search: str | None = None,
        visibility: str | None = None,
        grading_type: str | None = None,
        owner_user_id: int | None = None,
        has_active_bundle: bool | None = None,
    ) -> Self:
        qs = self
        if visibility:
            qs = qs.filter(visibility=visibility)
        if grading_type:
            qs = qs.filter(default_grading_spec__grading_type=grading_type)
        if owner_user_id is not None:
            qs = qs.filter(owner_user_id=owner_user_id)
        if has_active_bundle is not None:
            qs = qs.filter(default_grading_spec__active_bundle_id__isnull=not has_active_bundle)
        if search:
            query = Q(title__icontains=search) | Q(slug__icontains=search)
            if search.isdigit():
                query |= Q(id=int(search))
            qs = qs.filter(query)
        return qs
