from __future__ import annotations

from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request

from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.permissions import IsAuthenticatedWorkerHMAC
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.bundles.controllers.samples import ERROR_INVALID_HMAC_EXAMPLE
from reejudge.modules.bundles.services import BundleService


class WorkerBundleDownloadController(ReejudgeAPIView):
    authentication_classes = []
    permission_classes = [IsAuthenticatedWorkerHMAC]

    def __init__(
        self,
        service: BundleService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BundleService()

    @extend_schema(
        tags=["Worker Internal"],
        summary="Download immutable test case bundle by SHA-256 (Worker HMAC)",
        description=(
            "Streams a verified ZIP bundle (including manifest.json) to reejudge-worker. "
            "Requires Bearer token and constant-time HMAC-SHA256 headers over canonical path."
        ),
        parameters=[
            OpenApiParameter(
                name="Authorization",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.HEADER,
                required=True,
                description="Bearer <REEJUDGE_WORKER_API_KEY>",
            ),
            OpenApiParameter(
                name="X-Reejudge-Timestamp",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.HEADER,
                required=True,
                description="UTC Unix epoch seconds (±60s replay window).",
            ),
            OpenApiParameter(
                name="X-Reejudge-Signature",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.HEADER,
                required=True,
                description="Hex HMAC-SHA256 over GET\\n{path}\\n{timestamp}.",
            ),
        ],
        responses={
            (200, "application/zip"): OpenApiTypes.BINARY,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[ERROR_INVALID_HMAC_EXAMPLE],
    )
    def get(self, request: Request, problem_id: int, sha256: str) -> FileResponse:
        download = self._service.get_bundle_stream(problem_id, sha256)
        response = FileResponse(
            download.stream,
            content_type="application/zip",
            as_attachment=True,
            filename=download.filename,
        )
        response["X-Bundle-SHA256"] = download.sha256
        response["Content-Length"] = str(download.archive_size_bytes)
        return response
