from __future__ import annotations

from collections.abc import Callable

from drf_spectacular.openapi import AutoSchema
from rest_framework.response import Response
from rest_framework.views import APIView

from reejudge.core.errors.exception_handler import reejudge_exception_handler


class ReejudgeAPIView(APIView):
    """Base DRF view scoping Reejudge's OpenAPI schema and error envelope to plugin routes."""

    schema = AutoSchema()

    def get_exception_handler(self) -> Callable[..., Response | None]:
        return reejudge_exception_handler
