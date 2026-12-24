from __future__ import annotations

from io import BytesIO

from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.enums import BundleVerificationStatus
from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.permissions import IsCourseStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.bundles.controllers.requests import (
    BundleFilePathQuerySerializer,
    CopyFromProblemRequestSerializer,
    DeleteBundleFileQuerySerializer,
    UploadBundleFileRequestSerializer,
    UploadBundleRequestSerializer,
)
from reejudge.modules.bundles.controllers.responses import (
    BundleFileContentResponseSerializer,
    BundleFileListResponseSerializer,
    BundleResponseSerializer,
    CopyFromProblemResponseSerializer,
)
from reejudge.modules.bundles.controllers.samples import (
    BUNDLE_FILE_CONTENT_RESPONSE_EXAMPLE,
    BUNDLE_FILES_RESPONSE_EXAMPLE,
    BUNDLE_UPLOAD_READY_EXAMPLE,
    BUNDLE_UPLOAD_VERIFYING_EXAMPLE,
    COPY_FROM_REQUEST_EXAMPLE,
    COPY_FROM_RESPONSE_EXAMPLE,
    ERROR_INVALID_ZIP_EXAMPLE,
)
from reejudge.modules.bundles.services import BundleService


class BaseAdminBundleController(ReejudgeAPIView):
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


class AdminBundleUploadController(BaseAdminBundleController):
    parser_classes = [MultiPartParser]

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


class AdminProblemCopyFromController(BaseAdminBundleController):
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


class AdminProblemFilesController(BaseAdminBundleController):
    parser_classes = [MultiPartParser]

    @extend_schema(
        tags=["Admin Bundles"],
        summary="Upload one file directly to a problem's file collection",
        description=(
            "Adds or replaces one test case or helper file on the problem's latest collection "
            "(or creates an initial collection when no bundle exists yet) and stores a new "
            "immutable bundle version."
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
        examples=[BUNDLE_UPLOAD_READY_EXAMPLE, BUNDLE_UPLOAD_VERIFYING_EXAMPLE],
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = UploadBundleFileRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_id = int(request.user.id or 0)
        bundle = self._service.upload_bundle_file(
            serializer.to_input_dto(
                problem_id=problem_id,
                bundle_id=None,
                uploaded_by_user_id=user_id,
            )
        )
        http_status = (
            status.HTTP_201_CREATED
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        return Response(BundleResponseSerializer(bundle).data, status=http_status)


class AdminBundleFilesController(BaseAdminBundleController):
    parser_classes = [MultiPartParser]

    @extend_schema(
        tags=["Admin Bundles"],
        summary="List files in a problem test case bundle",
        description=(
            "Lists every extracted file path with size and category for course staff. "
            "The stored bundle archive itself remains immutable per version."
        ),
        responses={
            200: BundleFileListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[BUNDLE_FILES_RESPONSE_EXAMPLE],
    )
    def get(self, request: Request, problem_id: int, bundle_id: int) -> Response:
        del request
        result = self._service.list_bundle_files(problem_id, bundle_id)
        return Response(BundleFileListResponseSerializer(result).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin Bundles"],
        summary="Upload one file into a problem test case collection",
        description=(
            "Adds or replaces one file (test case input/output, scorer, communicator, grader, "
            "or helper) from a multipart upload and stores the result as a new immutable bundle "
            "version for the problem."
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
        examples=[BUNDLE_UPLOAD_READY_EXAMPLE, BUNDLE_UPLOAD_VERIFYING_EXAMPLE],
    )
    def post(self, request: Request, problem_id: int, bundle_id: int) -> Response:
        serializer = UploadBundleFileRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_id = int(request.user.id or 0)
        bundle = self._service.upload_bundle_file(
            serializer.to_input_dto(
                problem_id=problem_id,
                bundle_id=bundle_id,
                uploaded_by_user_id=user_id,
            )
        )
        http_status = (
            status.HTTP_201_CREATED
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        return Response(BundleResponseSerializer(bundle).data, status=http_status)

    @extend_schema(
        tags=["Admin Bundles"],
        summary="Delete one file or bulk-delete a scope from a problem test case collection",
        description=(
            "Removes either a single file (?path=...) or all files in a scope "
            "(?scope=test_data|helpers|all) and stores the remaining collection as a new "
            "immutable bundle version. Existing grading history stays pinned to its original SHA."
        ),
        parameters=[
            OpenApiParameter(
                name="path",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Single file path to remove from the problem collection.",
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
        examples=[BUNDLE_UPLOAD_READY_EXAMPLE],
    )
    def delete(self, request: Request, problem_id: int, bundle_id: int) -> Response:
        serializer = DeleteBundleFileQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        user_id = int(request.user.id or 0)
        bundle = self._service.delete_bundle_file(
            serializer.to_input_dto(
                problem_id=problem_id,
                bundle_id=bundle_id,
                uploaded_by_user_id=user_id,
            )
        )
        http_status = (
            status.HTTP_200_OK
            if bundle.verification_status == BundleVerificationStatus.READY.value
            else status.HTTP_202_ACCEPTED
        )
        return Response(BundleResponseSerializer(bundle).data, status=http_status)


class AdminBundleFileContentController(BaseAdminBundleController):
    @extend_schema(
        tags=["Admin Bundles"],
        summary="Preview a file inside an immutable testcase bundle",
        description=(
            "Reads a single file from the stored immutable ZIP archive for course staff. "
            "UTF-8 text is returned as-is up to 256 KiB; binary content is base64-encoded."
        ),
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
        examples=[BUNDLE_FILE_CONTENT_RESPONSE_EXAMPLE],
    )
    def get(self, request: Request, problem_id: int, bundle_id: int) -> Response:
        serializer = BundleFilePathQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        result = self._service.get_bundle_file_content(
            problem_id,
            bundle_id,
            str(serializer.validated_data["path"]),
        )
        return Response(
            BundleFileContentResponseSerializer(result).data,
            status=status.HTTP_200_OK,
        )


class AdminBundleFileDownloadController(BaseAdminBundleController):
    @extend_schema(
        tags=["Admin Bundles"],
        summary="Download a file from an immutable testcase bundle",
        description="Streams one raw file from the stored immutable ZIP archive to course staff.",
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
    def get(self, request: Request, problem_id: int, bundle_id: int) -> FileResponse:
        serializer = BundleFilePathQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        download = self._service.download_bundle_file(
            problem_id,
            bundle_id,
            str(serializer.validated_data["path"]),
        )
        return FileResponse(
            BytesIO(download.content),
            content_type="application/octet-stream",
            as_attachment=True,
            filename=download.filename,
        )
