from __future__ import annotations

from collections.abc import Callable

from rest_framework.response import Response
from rest_framework.views import APIView

from reejudge.core.errors.exception_handler import reejudge_exception_handler
from reejudge.core.pagination.schema import ReejudgeAutoSchema


# Scopes drf-spectacular AutoSchema and the canonical error handler to Reejudge routes.
class ReejudgeAPIView(APIView):
    schema = ReejudgeAutoSchema()

    def get_exception_handler(self) -> Callable[..., Response | None]:
        return reejudge_exception_handler
