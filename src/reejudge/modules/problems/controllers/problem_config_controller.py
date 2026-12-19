from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.permissions.rbac_permissions import IsCourseStaff, IsEnrolledOrStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.problems.controllers.requests import (
    UpdateProblemConfigRequestSerializer,
    UsageKeyQuerySerializer,
)
from reejudge.modules.problems.controllers.responses import (
    ErrorEnvelopeResponseSerializer,
    ProblemConfigResponseSerializer,
    ProblemSummaryResponseSerializer,
)
from reejudge.modules.problems.controllers.samples import (
    ERROR_INVALID_PAYLOAD_EXAMPLE,
    ERROR_NOT_FOUND_EXAMPLE,
    PROBLEM_CONFIG_RESPONSE_EXAMPLE,
    PROBLEM_SUMMARY_RESPONSE_EXAMPLE,
    UPDATE_PROBLEM_CONFIG_REQUEST_EXAMPLE,
)
from reejudge.modules.problems.services import ProblemConfigService


class ProblemByUsageKeyController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(
        self,
        service: ProblemConfigService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ProblemConfigService()

    def get_course_id(self, request: Request) -> str:
        usage_key = request.query_params.get("usage_key", "")
        return self._service.resolve_course_id_by_usage_key(usage_key)

    @extend_schema(
        tags=["Problems"],
        summary="Lookup problem summary by Open edX usage_key",
        description="Resolves an Open edX XBlock usage_key to its numeric problem_id and summary.",
        parameters=[UsageKeyQuerySerializer],
        responses={
            200: ProblemSummaryResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[PROBLEM_SUMMARY_RESPONSE_EXAMPLE, ERROR_NOT_FOUND_EXAMPLE],
    )
    def get(self, request: Request) -> Response:
        query_serializer = UsageKeyQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        summary = self._service.get_by_usage_key(query_serializer.validated_data["usage_key"])
        response_serializer = ProblemSummaryResponseSerializer(summary)
        return Response(response_serializer.data, status=status.HTTP_200_OK)


class AdminProblemConfigController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(
        self,
        service: ProblemConfigService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ProblemConfigService()

    def get_course_id(self, request: Request) -> str:
        problem_id = self.kwargs.get("problem_id")
        if isinstance(problem_id, int):
            return self._service.resolve_course_id(problem_id)
        return ""

    @extend_schema(
        tags=["Admin Problems"],
        summary="Get full problem grading configuration",
        description="Returns full problem configuration for course staff.",
        responses={
            200: ProblemConfigResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[PROBLEM_CONFIG_RESPONSE_EXAMPLE, ERROR_NOT_FOUND_EXAMPLE],
    )
    def get(self, request: Request, problem_id: int) -> Response:
        config = self._service.get_admin_config(problem_id)
        response_serializer = ProblemConfigResponseSerializer(config)
        return Response(response_serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin Problems"],
        summary="Update problem grading configuration",
        description="Validates and updates problem grading limits, scoring, checker, and policy.",
        request=UpdateProblemConfigRequestSerializer,
        responses={
            200: ProblemConfigResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[
            UPDATE_PROBLEM_CONFIG_REQUEST_EXAMPLE,
            PROBLEM_CONFIG_RESPONSE_EXAMPLE,
            ERROR_INVALID_PAYLOAD_EXAMPLE,
            ERROR_NOT_FOUND_EXAMPLE,
        ],
    )
    def put(self, request: Request, problem_id: int) -> Response:
        request_serializer = UpdateProblemConfigRequestSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        updated = self._service.update_admin_config(problem_id, request_serializer.to_dto())
        response_serializer = ProblemConfigResponseSerializer(updated)
        return Response(response_serializer.data, status=status.HTTP_200_OK)
