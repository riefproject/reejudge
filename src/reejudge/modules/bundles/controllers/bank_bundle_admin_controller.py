from __future__ import annotations

from io import BytesIO

from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.enums import BundleVerificationStatus
from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.bundles.controllers.requests import (
    BundleFilePathQuerySerializer,
    DeleteBundleFileQuerySerializer,
    UploadBundleFileRequestSerializer,
    UploadBundleRequestSerializer,
)
from reejudge.modules.bundles.controllers.responses import (
    BundleFileContentResponseSerializer,
    BundleFileListResponseSerializer,
    BundleResponseSerializer,
)
from reejudge.modules.bundles.services import BundleService


class BaseAdminBankBundleController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(
        self,
        service: BundleService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BundleService()


class AdminBankProblemBundleUploadController(BaseAdminBankBundleController):
    parser_classes = [MultiPartParser]

    @extend_schema(
        operation_id="admin_bank_problems_bundles_create",
        tags=["Admin Problem Bank"],
        summary="Upload immutable Judgels test case ZIP bundle to a canonical bank problem",
        description=(
            "Targets the bank problem's default GradingSpec directly (owner or global staff only)."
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
    )
    def post(self, request: Request, bank_problem_id: int) -> Response:
        serializer = UploadBundleRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_id = int(request.user.id or 0)
        bundle = self._service.upload_bank_bundle(
            request.user,
            serializer.to_bank_input_dto(
                bank_problem_id=bank_problem_id,
                uploaded_by_user_id=user_id,
            ),
        )
        http_status = (
            status.HTTP_201_CREATED
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        return Response(BundleResponseSerializer(bundle).data, status=http_status)


class AdminBankProblemFilesController(BaseAdminBankBundleController):
    parser_classes = [MultiPartParser]

    @extend_schema(
        operation_id="admin_bank_problems_files_create",
        tags=["Admin Problem Bank"],
        summary="Upload one file directly to a canonical bank problem's file collection",
        description=(
            "Adds or replaces one test case or helper file on the bank problem's latest "
            "collection (owner or global staff only)."
        ),
        request={"multipart/form-data": UploadBundleFileRequestSerializer},
        responses={
            201: BundleResponseSerializer,
            202: BundleResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, bank_problem_id: int) -> Response:
        serializer = UploadBundleFileRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_id = int(request.user.id or 0)
        bundle = self._service.upload_bank_bundle_file(
            request.user,
            serializer.to_bank_input_dto(
                bank_problem_id=bank_problem_id,
                bundle_id=None,
                uploaded_by_user_id=user_id,
            ),
        )
        http_status = (
            status.HTTP_201_CREATED
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        return Response(BundleResponseSerializer(bundle).data, status=http_status)


class AdminBankProblemBundleFilesController(BaseAdminBankBundleController):
    parser_classes = [MultiPartParser]

    @extend_schema(
        operation_id="admin_bank_problems_bundles_files_list",
        tags=["Admin Problem Bank"],
        summary="List files in a canonical bank problem's test case bundle",
        responses={
            200: BundleFileListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, bank_problem_id: int, bundle_id: int) -> Response:
        result = self._service.list_bank_bundle_files(request.user, bank_problem_id, bundle_id)
        return Response(BundleFileListResponseSerializer(result).data, status=status.HTTP_200_OK)

    @extend_schema(
        operation_id="admin_bank_problems_bundles_files_create",
        tags=["Admin Problem Bank"],
        summary="Upload one file into a canonical bank problem's bundle collection",
        request={"multipart/form-data": UploadBundleFileRequestSerializer},
        responses={
            201: BundleResponseSerializer,
            202: BundleResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, bank_problem_id: int, bundle_id: int) -> Response:
        serializer = UploadBundleFileRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_id = int(request.user.id or 0)
        bundle = self._service.upload_bank_bundle_file(
            request.user,
            serializer.to_bank_input_dto(
                bank_problem_id=bank_problem_id,
                bundle_id=bundle_id,
                uploaded_by_user_id=user_id,
            ),
        )
        http_status = (
            status.HTTP_201_CREATED
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        return Response(BundleResponseSerializer(bundle).data, status=http_status)

    @extend_schema(
        operation_id="admin_bank_problems_bundles_files_destroy",
        tags=["Admin Problem Bank"],
        summary="Delete one file or bulk-delete a scope from a bank problem's bundle collection",
        parameters=[
            OpenApiParameter(
                name="path",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Single file path to remove from the bank problem collection.",
            ),
            OpenApiParameter(
                name="scope",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                enum=["test_data", "helpers", "all"],
                description="Bulk delete scope ('test_data', 'helpers', or 'all').",
            ),
        ],
        responses={
            200: BundleResponseSerializer,
            202: BundleResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def delete(self, request: Request, bank_problem_id: int, bundle_id: int) -> Response:
        serializer = DeleteBundleFileQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        user_id = int(request.user.id or 0)
        bundle = self._service.delete_bank_bundle_file(
            request.user,
            serializer.to_bank_input_dto(
                bank_problem_id=bank_problem_id,
                bundle_id=bundle_id,
                uploaded_by_user_id=user_id,
            ),
        )
        http_status = (
            status.HTTP_200_OK
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        return Response(BundleResponseSerializer(bundle).data, status=http_status)


class AdminBankProblemBundleFileContentController(BaseAdminBankBundleController):
    @extend_schema(
        operation_id="admin_bank_problems_bundles_files_content_retrieve",
        tags=["Admin Problem Bank"],
        summary="Preview a file inside a canonical bank problem's testcase bundle",
        parameters=[
            OpenApiParameter(
                name="path",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=True,
                description="File path inside the bundle ZIP archive.",
            ),
        ],
        responses={
            200: BundleFileContentResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, bank_problem_id: int, bundle_id: int) -> Response:
        serializer = BundleFilePathQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        result = self._service.get_bank_bundle_file_content(
            request.user,
            bank_problem_id,
            bundle_id,
            str(serializer.validated_data["path"]),
        )
        return Response(
            BundleFileContentResponseSerializer(result).data,
            status=status.HTTP_200_OK,
        )


class AdminBankProblemBundleFileDownloadController(BaseAdminBankBundleController):
    @extend_schema(
        operation_id="admin_bank_problems_bundles_files_download_retrieve",
        tags=["Admin Problem Bank"],
        summary="Download a raw file from a canonical bank problem's testcase bundle",
        parameters=[
            OpenApiParameter(
                name="path",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=True,
                description="File path inside the bundle ZIP archive.",
            ),
        ],
        responses={
            (200, "application/octet-stream"): OpenApiTypes.BINARY,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, bank_problem_id: int, bundle_id: int) -> FileResponse:
        serializer = BundleFilePathQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        download = self._service.download_bank_bundle_file(
            request.user,
            bank_problem_id,
            bundle_id,
            str(serializer.validated_data["path"]),
        )
        return FileResponse(
            BytesIO(download.content),
            content_type="application/octet-stream",
            as_attachment=True,
            filename=download.filename,
        )
