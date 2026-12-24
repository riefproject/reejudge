from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from typing import ParamSpec, TypeVar

from rest_framework.request import Request

from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.core.pagination.dtos import PageRequestDTO, PaginationSpec, SortDirection

PAGINATION_SPEC_ATTR = "_reejudge_pagination_spec"
REQUEST_PAGINATION_ATTR = "_reejudge_pagination"

P = ParamSpec("P")
R = TypeVar("R")

_VALID_DIRS = frozenset(item.value for item in SortDirection)


def _parse_positive_int(
    raw: str | None,
    *,
    field: str,
    default: int,
    max_value: int | None = None,
) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise InvalidPayloadError(
            f"{field} must be an integer.",
            details={"field": field},
        ) from exc
    if value < 1:
        raise InvalidPayloadError(
            f"{field} must be at least 1.",
            details={"field": field},
        )
    if max_value is not None and value > max_value:
        raise InvalidPayloadError(
            f"{field} must be at most {max_value}.",
            details={"field": field, "max": max_value},
        )
    return value


def parse_pagination_params(
    query_params: Mapping[str, str],
    spec: PaginationSpec,
) -> PageRequestDTO:
    page = _parse_positive_int(query_params.get("page"), field="page", default=1)

    raw_size = query_params.get("size")
    size_field = "size"
    if raw_size is None or raw_size.strip() == "":
        raw_size = query_params.get("page_size")
        size_field = "page_size" if raw_size is not None else "size"
    size = _parse_positive_int(
        raw_size,
        field=size_field,
        default=spec.default_size,
        max_value=spec.max_size,
    )

    raw_dir = (query_params.get("dir") or spec.default_dir).strip().lower()
    if raw_dir not in _VALID_DIRS:
        raise InvalidPayloadError(
            "dir must be 'asc' or 'desc'.",
            details={"field": "dir", "allowed": sorted(_VALID_DIRS)},
        )

    raw_sort_by = (query_params.get("sortBy") or spec.default_sort_by).strip()
    if "," in raw_sort_by or raw_sort_by not in spec.sort_fields:
        raise InvalidPayloadError(
            "Invalid sortBy column. Only a single supported column is allowed.",
            details={"field": "sortBy", "allowed": list(spec.sort_fields.keys())},
        )

    return PageRequestDTO(
        page=page,
        size=size,
        sort_by=raw_sort_by,
        sort_dir=raw_dir,
        order_by_field=spec.sort_fields[raw_sort_by],
        tie_breaker=spec.tie_breaker,
    )


def get_pagination(request: Request) -> PageRequestDTO:
    page_req = getattr(request, REQUEST_PAGINATION_ATTR, None)
    if not isinstance(page_req, PageRequestDTO):
        raise RuntimeError("Request is missing pagination context. Apply @paginate to the handler.")
    return page_req


def paginate(
    *,
    sort_fields: Mapping[str, str],
    default_sort_by: str,
    default_dir: str = SortDirection.ASC.value,
    default_size: int = 20,
    max_size: int = 100,
    tie_breaker: str | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Declarative DRF handler decorator parsing page, size, sortBy (single column), and dir."""
    if default_sort_by not in sort_fields:
        raise ValueError(f"default_sort_by '{default_sort_by}' must exist in sort_fields.")
    normalized_dir = default_dir.strip().lower()
    if normalized_dir not in _VALID_DIRS:
        raise ValueError(f"default_dir '{default_dir}' must be 'asc' or 'desc'.")

    spec = PaginationSpec(
        sort_fields=dict(sort_fields),
        default_sort_by=default_sort_by,
        default_dir=normalized_dir,
        default_size=default_size,
        max_size=max_size,
        tie_breaker=tie_breaker,
    )

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            request = next((arg for arg in args if isinstance(arg, Request)), None)
            if request is not None:
                parsed = parse_pagination_params(request.query_params, spec)
                setattr(request, REQUEST_PAGINATION_ATTR, parsed)
            return func(*args, **kwargs)

        setattr(wrapped, PAGINATION_SPEC_ATTR, spec)
        return wrapped

    return decorator
