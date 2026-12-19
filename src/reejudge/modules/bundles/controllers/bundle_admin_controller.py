from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.enums import BundleVerificationStatus
from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.permissions import IsCourseStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.bundles.controllers.requests import (
    CopyFromProblemRequestSerializer,
    UploadBundleRequestSerializer,
)
from reejudge.modules.bundles.controllers.responses import (
    BundleResponseSerializer,
    CopyFromProblemResponseSerializer,
)
from reejudge.modules.bundles.controllers.samples import (
    BUNDLE_UPLOAD_READY_EXAMPLE,
    BUNDLE_UPLOAD_VERIFYING_EXAMPLE,
    COPY_FROM_REQUEST_EXAMPLE,
    COPY_FROM_RESPONSE_EXAMPLE,
    ERROR_INVALID_ZIP_EXAMPLE,
)
from reejudge.modules.bundles.services import BundleService


class AdminBundleUploadController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]
    parser_classes = [MultiPartParser]

    def __init__(
        self,
        service: BundleService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BundleService()

    def get_course_id(self, request: Request) -> str:
        problem_id = self.kwargs.get("problem_id")
        if isinstance(problem_id, int):
            return self._service.resolve_course_id(problem_id)
        return ""

    @extend_schema(
        tags=["Admin Bundles"],
        summary="Upload immutable Judgels test case ZIP bundle",
        description=(
            "Validates a ZIP archive against Zip Bomb/Zip Slip/symlink attacks, "
            "auto-detects Judgels test groups, embeds canonical manifest.json, and "
            "stores the immutable SHA-256 bundle."
        ),
        request={"multipart/form-data": UploadBundleRequestSerializer},
        responses={
            201: BundleResponseSerializer,
            202: BundleResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[
            BUNDLE_UPLOAD_READY_EXAMPLE,
            BUNDLE_UPLOAD_VERIFYING_EXAMPLE,
            ERROR_INVALID_ZIP_EXAMPLE,
        ],
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = UploadBundleRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_id = int(request.user.id or 0)
        bundle = self._service.upload_bundle(
            serializer.to_input_dto(problem_id=problem_id, uploaded_by_user_id=user_id)
        )
        http_status = (
            status.HTTP_201_CREATED
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        response_serializer = BundleResponseSerializer(bundle)
        return Response(response_serializer.data, status=http_status)


class AdminProblemCopyFromController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(
        self,
        service: BundleService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BundleService()

    def get_course_id(self, request: Request) -> str:
        del request
        problem_id = self.kwargs.get("problem_id")
        if isinstance(problem_id, int):
            return self._service.resolve_course_id(problem_id)
        return ""

    @extend_schema(
        tags=["Admin Bundles"],
        summary="Copy grading configuration and active testcase bundle from another problem",
        description=(
            "Requires course staff permission on both the target and source courses. "
            "Copies grading config and links an immutable testcase bundle reference to the target."
        ),
        request=CopyFromProblemRequestSerializer,
        responses={
            200: CopyFromProblemResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[
            COPY_FROM_REQUEST_EXAMPLE,
            COPY_FROM_RESPONSE_EXAMPLE,
        ],
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = CopyFromProblemRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_id = int(request.user.id or 0)
        result = self._service.copy_from_problem(
            serializer.to_input_dto(target_problem_id=problem_id, actor_user_id=user_id),
            actor_user=request.user,
        )
        return Response(CopyFromProblemResponseSerializer(result).data, status=status.HTTP_200_OK)
