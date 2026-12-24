from __future__ import annotations

from typing import TypeVar

from django.db.models import Model, QuerySet

from reejudge.core.pagination.dtos import PageRequestDTO

T = TypeVar("T", bound=Model)


def paginate_queryset(
    queryset: QuerySet[T],
    page_req: PageRequestDTO,
) -> tuple[int, list[T]]:
    """Apply deterministic single-column ordering and offset/limit slicing to a QuerySet."""
    total_count = int(queryset.count())
    ordered = queryset.order_by(*page_req.orm_order_by())
    rows = list(ordered[page_req.offset : page_req.offset + page_req.limit])
    return total_count, rows
