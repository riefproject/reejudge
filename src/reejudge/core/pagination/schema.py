from __future__ import annotations

from drf_spectacular.openapi import AutoSchema
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter

from reejudge.core.pagination.decorator import PAGINATION_SPEC_ATTR
from reejudge.core.pagination.dtos import PaginationSpec, SortDirection


def build_pagination_openapi_parameters(spec: PaginationSpec) -> list[OpenApiParameter]:
    return [
        OpenApiParameter(
            name="page",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            required=False,
            default=1,
            description="1-based page number.",
        ),
        OpenApiParameter(
            name="size",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            required=False,
            default=spec.default_size,
            description=f"Number of rows per page (1..{spec.max_size}).",
        ),
        OpenApiParameter(
            name="page_size",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            required=False,
            deprecated=True,
            description="Legacy alias for 'size'.",
        ),
        OpenApiParameter(
            name="sortBy",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            required=False,
            default=spec.default_sort_by,
            enum=list(spec.sort_fields.keys()),
            description="Single column name to sort by.",
        ),
        OpenApiParameter(
            name="dir",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            required=False,
            default=spec.default_dir,
            enum=[SortDirection.ASC.value, SortDirection.DESC.value],
            description="Sort direction ('asc' or 'desc').",
        ),
    ]


class ReejudgeAutoSchema(AutoSchema):
    """AutoSchema subclass exposing @paginate parameters in OpenAPI automatically."""

    def get_override_parameters(self) -> list[OpenApiParameter]:
        params = list(super().get_override_parameters())
        method_name = self.method.lower()
        handler = getattr(self.view, method_name, None)
        spec = getattr(handler, PAGINATION_SPEC_ATTR, None)
        if isinstance(spec, PaginationSpec):
            existing_names = {
                getattr(p, "name", None) for p in params if isinstance(p, OpenApiParameter)
            }
            for param in build_pagination_openapi_parameters(spec):
                if param.name not in existing_names:
                    params.append(param)
        return params
