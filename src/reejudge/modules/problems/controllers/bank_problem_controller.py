from __future__ import annotations

from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.enums import AttachBankProblemMode
from reejudge.core.pagination import get_pagination, paginate
from reejudge.core.permissions.rbac_permissions import IsCourseStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.bundles.services.manifest_plan_adapter import BundleManifestPlanAdapter
from reejudge.modules.problems.controllers.requests import (
    AdminBankProblemsQuerySerializer,
    AttachBankProblemRequestSerializer,
    AutoPopulateRequestSerializer,
    CreateBankProblemRequestSerializer,
    ForkBankProblemRequestSerializer,
    PreviewStatementRequestSerializer,
    UpdateBankProblemRequestSerializer,
    UploadBankProblemAssetRequestSerializer,
)
from reejudge.modules.problems.controllers.responses import (
    AutoPopulatePlanResponseSerializer,
    BankProblemAssetListResponseSerializer,
    BankProblemAssetResponseSerializer,
    BankProblemDetailResponseSerializer,
    BankProblemListResponseSerializer,
    ErrorEnvelopeResponseSerializer,
    PreviewStatementResponseSerializer,
    ProblemConfigResponseSerializer,
)
from reejudge.modules.problems.dtos.bank_problem_dto import BankProblemFilterDTO
from reejudge.modules.problems.services.bank_problem_asset_service import BankProblemAssetService
from reejudge.modules.problems.services.bank_problem_service import BankProblemService
from reejudge.modules.problems.services.problem_config_service import ProblemConfigService

_BANK_SORT_FIELDS: dict[str, str] = {
    "id": "id",
    "title": "title",
    "slug": "slug",
    "visibility": "visibility",
    "grading_type": "grading_type",
    "placement_count": "placement_count",
    "created_at": "created_at",
    "updated_at": "updated_at",
}


class AdminBankProblemsController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: BankProblemService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BankProblemService()

    @extend_schema(
        operation_id="admin_bank_problems_list",
        tags=["Admin Problem Bank"],
        summary="List and search canonical problems in the Problem Bank",
        description=(
            "Returns paginated canonical problems visible to the authenticated staff member "
            "(owned problems, SHARED_STAFF problems, or problems used by courses where the "
            "caller is course staff)."
        ),
        parameters=[AdminBankProblemsQuerySerializer],
        responses={
            200: BankProblemListResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    @paginate(
        sort_fields=_BANK_SORT_FIELDS,
        default_sort_by="updated_at",
        default_dir="desc",
        tie_breaker="id",
    )
    def get(self, request: Request) -> Response:
        query = AdminBankProblemsQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        page_req = get_pagination(request)
        data = query.validated_data
        page = self._service.list_bank_problems(
            request.user,
            BankProblemFilterDTO(
                search=(data.get("search") or "").strip() or None,
                visibility=data.get("visibility") or None,
                grading_type=data.get("grading_type") or None,
                owner_only=bool(data.get("owner_only")),
                has_active_bundle=data.get("has_active_bundle"),
                page_request=page_req,
            ),
        )
        payload = {
            "page": page_req.page,
            "size": page_req.size,
            "page_size": page_req.size,
            "total_count": page.total_count,
            "sort_by": page_req.sort_by,
            "dir": page_req.sort_dir,
            "results": page.results,
        }
        return Response(
            BankProblemListResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Admin Problem Bank"],
        summary="Create a new canonical problem in the Problem Bank",
        description=(
            "Creates an independent BankProblem with dual HTML/Markdown sanitized statement "
            "and grading configuration."
        ),
        request=CreateBankProblemRequestSerializer,
        responses={
            201: BankProblemDetailResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        serializer = CreateBankProblemRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        created = self._service.create_bank_problem(
            request.user,
            serializer.to_dto(owner_user_id=int(request.user.id or 0)),
        )
        return Response(
            BankProblemDetailResponseSerializer(created).data,
            status=status.HTTP_201_CREATED,
        )


class AdminBankProblemDetailController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: BankProblemService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = (
            service
            if service is not None
            else BankProblemService(manifest_port=BundleManifestPlanAdapter())
        )

    @extend_schema(
        operation_id="admin_bank_problems_retrieve",
        tags=["Admin Problem Bank"],
        summary="Get canonical bank problem detail including placements, assets, and grading plan",
        responses={
            200: BankProblemDetailResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, bank_problem_id: int) -> Response:
        detail = self._service.get_bank_problem(request.user, bank_problem_id)
        return Response(
            BankProblemDetailResponseSerializer(detail).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Admin Problem Bank"],
        summary="Update canonical bank problem statement, grading config, or grading plan",
        description="Restricted to the problem owner or global staff.",
        request=UpdateBankProblemRequestSerializer,
        responses={
            200: BankProblemDetailResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
    )
    def patch(self, request: Request, bank_problem_id: int) -> Response:
        serializer = UpdateBankProblemRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = self._service.update_bank_problem(
            request.user,
            bank_problem_id,
            serializer.to_dto(),
        )
        return Response(
            BankProblemDetailResponseSerializer(updated).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Admin Problem Bank"],
        summary="Delete an unreferenced canonical bank problem",
        description="Returns 409 PROBLEM_IN_USE if any course unit placement still references it.",
        responses={
            204: OpenApiResponse(description="Bank problem deleted."),
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
    )
    def delete(self, request: Request, bank_problem_id: int) -> Response:
        self._service.delete_bank_problem(request.user, bank_problem_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminBankProblemForkController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: BankProblemService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = (
            service
            if service is not None
            else BankProblemService(manifest_port=BundleManifestPlanAdapter())
        )

    @extend_schema(
        operation_id="admin_bank_problems_fork_create",
        tags=["Admin Problem Bank"],
        summary="Fork a canonical bank problem into a new independent problem",
        description=(
            "Creates a fully independent BankProblem copy (forked_from = source) cloning "
            "statement, image assets, grading configuration, starter code, and active bundle "
            "reference. Subsequent edits to either problem never affect the other."
        ),
        request=ForkBankProblemRequestSerializer,
        responses={
            201: BankProblemDetailResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, bank_problem_id: int) -> Response:
        serializer = ForkBankProblemRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        forked = self._service.fork_bank_problem(
            request.user,
            bank_problem_id,
            title=serializer.validated_data.get("title"),
            slug=serializer.validated_data.get("slug"),
            visibility=serializer.validated_data.get("visibility"),
        )
        return Response(
            BankProblemDetailResponseSerializer(forked).data,
            status=status.HTTP_201_CREATED,
        )


class AdminBankProblemAutoPopulateController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: BankProblemService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = (
            service
            if service is not None
            else BankProblemService(manifest_port=BundleManifestPlanAdapter())
        )

    @extend_schema(
        operation_id="admin_bank_problems_auto_populate_create",
        tags=["Admin Problem Bank"],
        summary="Propose test_data and subtask_points from a bank problem's active bundle files",
        description=(
            "Auto-detects sample/official test groups and default subtask weights from the "
            "bank problem's uploaded files without persisting any changes."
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
    def post(self, request: Request, bank_problem_id: int) -> Response:
        serializer = AutoPopulateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        proposal = self._service.auto_populate_bank_grading_plan(
            request.user,
            bank_problem_id,
            grading_type=serializer.validated_data.get("grading_type"),
            scoring_style=serializer.validated_data.get("scoring_style"),
        )
        return Response(
            AutoPopulatePlanResponseSerializer(proposal).data,
            status=status.HTTP_200_OK,
        )


class AdminStatementPreviewController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: BankProblemService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BankProblemService()

    @extend_schema(
        tags=["Admin Problem Bank"],
        summary="Render and sanitize a Markdown or HTML statement for live preview",
        request=PreviewStatementRequestSerializer,
        responses={
            200: PreviewStatementResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        serializer = PreviewStatementRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        stmt_fmt, norm_src, rendered_html = self._service.preview_statement(
            statement_format=serializer.validated_data["statement_format"],
            statement_source=serializer.validated_data["statement_source"],
        )
        return Response(
            PreviewStatementResponseSerializer(
                {
                    "statement_format": stmt_fmt,
                    "statement_source": norm_src,
                    "statement_html": rendered_html,
                }
            ).data,
            status=status.HTTP_200_OK,
        )


class AdminBankProblemAssetsController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def __init__(self, service: BankProblemAssetService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BankProblemAssetService()

    @extend_schema(
        tags=["Admin Problem Bank"],
        summary="List statement image assets for a canonical bank problem",
        responses={
            200: BankProblemAssetListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, bank_problem_id: int) -> Response:
        assets = self._service.list_assets(request.user, bank_problem_id)
        return Response(
            BankProblemAssetListResponseSerializer(
                {"bank_problem_id": bank_problem_id, "assets": assets}
            ).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Admin Problem Bank"],
        summary="Upload a statement image asset (PNG/JPEG/WebP/GIF, max 5 MiB)",
        request=UploadBankProblemAssetRequestSerializer,
        responses={
            201: BankProblemAssetResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, bank_problem_id: int) -> Response:
        serializer = UploadBankProblemAssetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uploaded = serializer.validated_data["file"]
        asset = self._service.upload_asset(
            request.user,
            bank_problem_id,
            filename=str(getattr(uploaded, "name", "image.png") or "image.png"),
            raw_bytes=uploaded.read(),
        )
        return Response(
            BankProblemAssetResponseSerializer(asset).data,
            status=status.HTTP_201_CREATED,
        )


class AdminBankProblemAssetDeleteController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: BankProblemAssetService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BankProblemAssetService()

    @extend_schema(
        tags=["Admin Problem Bank"],
        summary="Delete a statement image asset from a canonical bank problem",
        responses={
            204: OpenApiResponse(description="Asset deleted."),
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def delete(self, request: Request, bank_problem_id: int, asset_id: int) -> Response:
        self._service.delete_asset(request.user, bank_problem_id, asset_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class BankProblemAssetServeController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: BankProblemAssetService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else BankProblemAssetService()

    @extend_schema(
        tags=["Problems"],
        summary="Serve a statement image asset for enrolled learners and staff",
        responses={
            (200, "image/*"): OpenApiTypes.BINARY,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, bank_problem_id: int, filename: str) -> FileResponse:
        download = self._service.download_asset(request.user, bank_problem_id, filename)
        response = FileResponse(
            download.stream,
            content_type=download.content_type,
        )
        response["Content-Length"] = str(download.size_bytes)
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, max-age=3600"
        return response


class AdminPlacementAttachBankProblemController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(
        self,
        bank_service: BankProblemService | None = None,
        config_service: ProblemConfigService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._bank_service = bank_service if bank_service is not None else BankProblemService()
        self._config_service = (
            config_service if config_service is not None else ProblemConfigService()
        )

    def get_course_id(self, request: Request) -> str:
        del request
        problem_id = self.kwargs.get("problem_id")
        return (
            self._config_service.resolve_course_id(problem_id)
            if isinstance(problem_id, int)
            else ""
        )

    @extend_schema(
        tags=["Admin Problems"],
        summary="Attach or fork a canonical bank problem onto a course unit placement",
        description=(
            "With mode=LINK (default), links this unit to the exact same canonical BankProblem. "
            "With mode=FORK, creates an independent forked copy (forked_from = target) and "
            "attaches this unit to the new copy."
        ),
        request=AttachBankProblemRequestSerializer,
        responses={
            200: ProblemConfigResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = AttachBankProblemRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = self._bank_service.attach_placement_to_bank_problem(
            request.user,
            problem_id,
            bank_problem_id=serializer.validated_data.get("bank_problem_id"),
            source_placement_id=serializer.validated_data.get("source_placement_id"),
            mode=str(serializer.validated_data.get("mode", AttachBankProblemMode.LINK.value)),
            title=serializer.validated_data.get("title"),
            slug=serializer.validated_data.get("slug"),
        )
        return Response(
            ProblemConfigResponseSerializer(updated).data,
            status=status.HTTP_200_OK,
        )


class AdminPlacementForkBankProblemController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(
        self,
        bank_service: BankProblemService | None = None,
        config_service: ProblemConfigService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._bank_service = bank_service if bank_service is not None else BankProblemService()
        self._config_service = (
            config_service if config_service is not None else ProblemConfigService()
        )

    def get_course_id(self, request: Request) -> str:
        del request
        problem_id = self.kwargs.get("problem_id")
        return (
            self._config_service.resolve_course_id(problem_id)
            if isinstance(problem_id, int)
            else ""
        )

    @extend_schema(
        tags=["Admin Problems"],
        summary="Fork a unit's current problem into a new independent canonical bank problem",
        description=(
            "Creates a new independent BankProblem cloned from this unit's current statement, "
            "grading config, active bundle, and image assets, then attaches this unit to it."
        ),
        request=ForkBankProblemRequestSerializer,
        responses={
            200: ProblemConfigResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = ForkBankProblemRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = self._bank_service.fork_placement_bank_problem(
            request.user,
            problem_id,
            title=serializer.validated_data.get("title"),
            slug=serializer.validated_data.get("slug"),
        )
        return Response(
            ProblemConfigResponseSerializer(updated).data,
            status=status.HTTP_200_OK,
        )
