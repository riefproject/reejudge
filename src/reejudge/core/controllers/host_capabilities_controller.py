from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.controllers.responses import HostCapabilitiesResponseSerializer
from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.host_registry import get_host_capabilities
from reejudge.core.views import ReejudgeAPIView


class HostCapabilitiesController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Host"],
        summary="Get active host integration capabilities",
        description=(
            "Returns which optional host integrations (gradebook sync, problem directory sync, "
            "subsection binding, exam focus lock) are active in the current runtime."
        ),
        responses={
            200: HostCapabilitiesResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        del request
        caps = get_host_capabilities()
        response = Response(
            HostCapabilitiesResponseSerializer(caps).data,
            status=status.HTTP_200_OK,
        )
        response["Cache-Control"] = "private, no-store"
        return response
