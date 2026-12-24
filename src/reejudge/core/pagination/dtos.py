from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum


class SortDirection(StrEnum):
    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True, slots=True)
class PaginationSpec:
    sort_fields: Mapping[str, str]
    default_sort_by: str
    default_dir: str = SortDirection.ASC.value
    default_size: int = 20
    max_size: int = 100
    tie_breaker: str | None = None


@dataclass(frozen=True, slots=True)
class PageRequestDTO:
    page: int
    size: int
    sort_by: str
    sort_dir: str
    order_by_field: str
    tie_breaker: str | None = None

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size

    @property
    def limit(self) -> int:
        return self.size

    def orm_order_by(self) -> tuple[str, ...]:
        prefix = "-" if self.sort_dir == SortDirection.DESC.value else ""
        primary = f"{prefix}{self.order_by_field}"
        if self.tie_breaker and self.tie_breaker != self.order_by_field:
            return (primary, f"{prefix}{self.tie_breaker}")
        return (primary,)
