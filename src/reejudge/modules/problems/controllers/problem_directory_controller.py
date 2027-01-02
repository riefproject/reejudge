from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.pagination import PageRequestDTO, get_pagination, paginate
from reejudge.core.permissions.rbac_permissions import IsCourseStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.problems.controllers.requests.problem_config_request import (
    AdminCourseProblemsQuerySerializer,
)
from reejudge.modules.problems.controllers.responses import (
    ErrorEnvelopeResponseSerializer,
    ProblemDirectoryListResponseSerializer,
    ProblemDirectorySyncResponseSerializer,
)
from reejudge.modules.problems.dtos.directory_dto import ProblemDirectoryFilterDTO
from reejudge.modules.problems.interfaces import get_problem_directory_store
from reejudge.modules.problems.services.problem_directory_service import ProblemDirectoryService
from reejudge.modules.submissions.services.read_model_sync_adapter import (
    SubmissionReadModelMetadataSyncAdapter,
)

_PROBLEM_DIRECTORY_SORT_FIELDS: dict[str, str] = {
    "problem_id": "id",
    "id": "id",
    "title": "title",
    "course_id": "course_id",
    "chapter": "chapter",
    "subchapter": "subchapter",
    "slug": "slug",
    "mode": "mode",
    "grading_type": "effective_grading_type",
    "scoring_style": "effective_scoring_style",
    "updated_at": "updated_at",
}


def _to_directory_filter_dto(
    data: dict[str, object],
    page_req: PageRequestDTO,
) -> ProblemDirectoryFilterDTO:
    def _clean(key: str) -> str | None:
        raw = data.get(key)
        return raw.strip() or None if isinstance(raw, str) else None

    raw_prob_id = data.get("problem_id")
    raw_exclude_id = data.get("exclude_problem_id")
    raw_has_bundle = data.get("has_active_bundle")
    return ProblemDirectoryFilterDTO(
        problem_id=raw_prob_id if isinstance(raw_prob_id, int) else None,
        exclude_problem_id=raw_exclude_id if isinstance(raw_exclude_id, int) else None,
        has_active_bundle=raw_has_bundle if isinstance(raw_has_bundle, bool) else None,
        title=_clean("title"),
        course=_clean("course"),
        chapter=_clean("chapter"),
        subchapter=_clean("subchapter"),
        slug=_clean("slug"),
        search=_clean("search"),
        limit=page_req.limit,
        offset=page_req.offset,
        page_request=page_req,
    )


class AdminCourseProblemsController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(
        self,
        service: ProblemDirectoryService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service

    def _get_service(self) -> ProblemDirectoryService:
        if self._service is not None:
            return self._service
        return ProblemDirectoryService(
            directory_store=get_problem_directory_store(),
            metadata_sync=SubmissionReadModelMetadataSyncAdapter(),
        )

    def get_course_id(self, request: Request) -> str:
        del request
        course_id = self.kwargs.get("course_id")
        return str(course_id) if course_id else ""

    @extend_schema(
        tags=["Admin Problems"],
        summary="List and filter problems in a course directory",
        description=(
            "Returns paginated course problems with denormalized title, chapter, slug, and "
            "bundle summary. Supports combined filters on problem_id, title, course, chapter, "
            "and slug, single-column sorting via sortBy/dir, and auto-syncs from Open edX Studio "
            "when the course directory is empty."
        ),
        parameters=[AdminCourseProblemsQuerySerializer],
        responses={
            200: ProblemDirectoryListResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    @paginate(
        sort_fields=_PROBLEM_DIRECTORY_SORT_FIELDS,
        default_sort_by="chapter",
        default_dir="asc",
        tie_breaker="id",
    )
    def get(self, request: Request, course_id: str) -> Response:
        query = AdminCourseProblemsQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        page_req = get_pagination(request)

        directory_page = self._get_service().list_course_problems(
            course_id,
            _to_directory_filter_dto(query.validated_data, page_req),
        )
        payload = {
            "page": page_req.page,
            "size": page_req.size,
            "page_size": page_req.size,
            "total_count": directory_page.total_count,
            "sort_by": page_req.sort_by,
            "dir": page_req.sort_dir,
            "results": directory_page.results,
        }
        return Response(
            ProblemDirectoryListResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )


class AdminMyProblemsController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(
        self,
        service: ProblemDirectoryService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ProblemDirectoryService()

    @extend_schema(
        tags=["Admin Problems"],
        summary="List all problems across courses where the current user is course staff",
        description=(
            "Returns paginated problems across every course where the authenticated user holds "
            "course-staff permission, supporting search, column filters, exclude_problem_id, "
            "and single-column sorting via sortBy/dir (ideal for cross-course Copy TC)."
        ),
        parameters=[AdminCourseProblemsQuerySerializer],
        responses={
            200: ProblemDirectoryListResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    @paginate(
        sort_fields=_PROBLEM_DIRECTORY_SORT_FIELDS,
        default_sort_by="course_id",
        default_dir="asc",
        tie_breaker="id",
    )
    def get(self, request: Request) -> Response:
        query = AdminCourseProblemsQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        page_req = get_pagination(request)

        directory_page = self._service.list_accessible_problems(
            request.user,
            _to_directory_filter_dto(query.validated_data, page_req),
        )
        payload = {
            "page": page_req.page,
            "size": page_req.size,
            "page_size": page_req.size,
            "total_count": directory_page.total_count,
            "sort_by": page_req.sort_by,
            "dir": page_req.sort_dir,
            "results": directory_page.results,
        }
        return Response(
            ProblemDirectoryListResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )


class AdminCourseProblemsSyncController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(
        self,
        service: ProblemDirectoryService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._service = service

    def _get_service(self) -> ProblemDirectoryService:
        if self._service is not None:
            return self._service
        return ProblemDirectoryService(
            directory_store=get_problem_directory_store(),
            metadata_sync=SubmissionReadModelMetadataSyncAdapter(),
        )

    def get_course_id(self, request: Request) -> str:
        del request
        course_id = self.kwargs.get("course_id")
        return str(course_id) if course_id else ""

    @extend_schema(
        tags=["Admin Problems"],
        summary="Sync course problems from Open edX Studio modulestore",
        description=(
            "Scans all Reejudge XBlocks in the course modulestore and upserts their "
            "denormalized title, chapter, slug, and course_id into the problem directory."
        ),
        request=None,
        responses={
            200: ProblemDirectorySyncResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, course_id: str) -> Response:
        del request
        result = self._get_service().sync_course_problems(course_id)
        return Response(
            ProblemDirectorySyncResponseSerializer(result).data,
            status=status.HTTP_200_OK,
        )
