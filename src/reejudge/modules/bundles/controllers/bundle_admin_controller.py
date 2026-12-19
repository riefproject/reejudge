from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from reejudge.core.enums import BundleVerificationStatus
from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.permissions import IsCourseStaff
from reejudge.modules.bundles.controllers.requests import UploadBundleRequestSerializer
from reejudge.modules.bundles.controllers.responses import BundleResponseSerializer
from reejudge.modules.bundles.controllers.samples import (
    BUNDLE_UPLOAD_READY_EXAMPLE,
    BUNDLE_UPLOAD_VERIFYING_EXAMPLE,
    ERROR_INVALID_ZIP_EXAMPLE,
)
from reejudge.modules.bundles.services import BundleService


class AdminBundleUploadController(APIView):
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
