from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import CourseAccessPort
from reejudge.core.permissions.rbac_permissions import IsCourseStaff, IsEnrolledOrStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.bundles.services.manifest_plan_adapter import BundleManifestPlanAdapter
from reejudge.modules.problems.controllers.requests import (
    AutoPopulateRequestSerializer,
    UpdateProblemConfigRequestSerializer,
    UsageKeyQuerySerializer,
)
from reejudge.modules.problems.controllers.responses import (
    AutoPopulatePlanResponseSerializer,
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
from reejudge.modules.submissions.services.read_model_sync_adapter import (
    SubmissionReadModelMetadataSyncAdapter,
)


class ProblemByUsageKeyController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]
    access_port: CourseAccessPort | None = None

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
            409: ErrorEnvelopeResponseSerializer,
        },
        examples=[PROBLEM_SUMMARY_RESPONSE_EXAMPLE, ERROR_NOT_FOUND_EXAMPLE],
    )
    def get(self, request: Request) -> Response:
        query_serializer = UsageKeyQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        usage_key = query_serializer.validated_data["usage_key"]
        course_id = self._service.resolve_course_id_by_usage_key(usage_key)
        access_port = self.access_port or get_course_access_adapter()
        is_staff = access_port.is_course_staff(request.user, course_id)
        user_id = int(request.user.id) if getattr(request.user, "id", None) is not None else None
        summary = self._service.get_by_usage_key(
            usage_key,
            is_staff=is_staff,
            user_id=user_id,
        )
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
        self._service = (
            service
            if service is not None
            else ProblemConfigService(
                manifest_port=BundleManifestPlanAdapter(),
                metadata_sync=SubmissionReadModelMetadataSyncAdapter(),
            )
        )

    def get_course_id(self, request: Request) -> str:
        problem_id = self.kwargs.get("problem_id")
        if isinstance(problem_id, int):
            return self._service.resolve_course_id(problem_id)
        return ""

    @extend_schema(
        tags=["Admin Problems"],
        summary="Get full problem grading configuration",
        description=(
            "Returns full problem configuration including test_data, subtask_points, "
            "custom_scorer_file, and communicator_file from the active/latest bundle."
        ),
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

    def _update(self, request: Request, problem_id: int) -> Response:
        request_serializer = UpdateProblemConfigRequestSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        actor_user_id = int(request.user.id or 0)
        actor_is_global_staff = bool(request.user.is_staff or request.user.is_superuser)
        updated = self._service.update_admin_config(
            problem_id,
            request_serializer.to_dto(),
            actor_user_id=actor_user_id,
            actor_is_global_staff=actor_is_global_staff,
        )
        response_serializer = ProblemConfigResponseSerializer(updated)
        return Response(response_serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin Problems"],
        summary="Update problem grading configuration",
        description=(
            "Validates and updates problem grading limits, scoring, checker, policy, and "
            "optional test_data/subtask_points/helper program plan."
        ),
        request=UpdateProblemConfigRequestSerializer,
        responses={
            200: ProblemConfigResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
        examples=[
            UPDATE_PROBLEM_CONFIG_REQUEST_EXAMPLE,
            PROBLEM_CONFIG_RESPONSE_EXAMPLE,
            ERROR_INVALID_PAYLOAD_EXAMPLE,
            ERROR_NOT_FOUND_EXAMPLE,
        ],
    )
    def put(self, request: Request, problem_id: int) -> Response:
        return self._update(request, problem_id)

    @extend_schema(
        tags=["Admin Problems"],
        summary="Partially update problem grading configuration",
        description=(
            "Updates a subset of problem config fields (e.g. Engine, Languages, or Grading Plan) "
            "without overwriting unspecified fields."
        ),
        request=UpdateProblemConfigRequestSerializer,
        responses={
            200: ProblemConfigResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
    )
    def patch(self, request: Request, problem_id: int) -> Response:
        return self._update(request, problem_id)


class AdminProblemAutoPopulateController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(
        self,
        service: ProblemConfigService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = (
            service
            if service is not None
            else ProblemConfigService(
                manifest_port=BundleManifestPlanAdapter(),
                metadata_sync=SubmissionReadModelMetadataSyncAdapter(),
            )
        )

    def get_course_id(self, request: Request) -> str:
        del request
        problem_id = self.kwargs.get("problem_id")
        if isinstance(problem_id, int):
            return self._service.resolve_course_id(problem_id)
        return ""

    @extend_schema(
        tags=["Admin Problems"],
        summary="Propose test_data and subtask_points from active bundle files",
        description=(
            "Auto-detects sample/official test groups and default subtask weights from the "
            "problem's uploaded files without persisting any changes."
        ),
        request=AutoPopulateRequestSerializer,
        responses={
            200: AutoPopulatePlanResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = AutoPopulateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        proposal = self._service.auto_populate_grading_plan(
            problem_id,
            grading_type=serializer.validated_data.get("grading_type"),
            scoring_style=serializer.validated_data.get("scoring_style"),
        )
        return Response(
            AutoPopulatePlanResponseSerializer(proposal).data,
            status=status.HTTP_200_OK,
        )
