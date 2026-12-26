from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.pagination import get_pagination, paginate
from reejudge.core.permissions import IsCourseStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.submissions.controllers.requests import AdminSubmissionsQuerySerializer
from reejudge.modules.submissions.controllers.responses import (
    BulkRejudgeResponseSerializer,
    RejudgeResponseSerializer,
    SubmissionHistoryListResponseSerializer,
)
from reejudge.modules.submissions.controllers.samples import (
    BULK_REJUDGE_RESPONSE_EXAMPLE,
    REJUDGE_RESPONSE_EXAMPLE,
)
from reejudge.modules.submissions.dtos import AdminSubmissionFilterDTO
from reejudge.modules.submissions.services import RejudgeService, SubmissionQueryService


class AdminCourseSubmissionsController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: SubmissionQueryService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else SubmissionQueryService()

    @extend_schema(
        tags=["Admin Submissions"],
        summary="Monitor all course submissions with filters",
        description=(
            "Returns paginated course submissions for staff with optional problem, "
            "user, status, verdict, title, course, chapter, slug, username, source code "
            "filters, and single-column sorting via sortBy/dir."
        ),
        parameters=[AdminSubmissionsQuerySerializer],
        responses={
            200: SubmissionHistoryListResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    @paginate(
        sort_fields={
            "submission_id": "submission_id",
            "id": "submission_id",
            "problem_id": "problem_id",
            "problem_title": "problem_title",
            "title": "problem_title",
            "problem_slug": "problem_slug",
            "slug": "problem_slug",
            "chapter": "chapter",
            "subchapter": "subchapter",
            "course_id": "course_id",
            "user_id": "user_id",
            "username": "username",
            "language": "language",
            "status": "status",
            "verdict": "verdict",
            "raw_score": "raw_score",
            "max_time_ms": "max_time_ms",
            "max_memory_kb": "max_memory_kb",
            "submitted_at": "submitted_at",
            "graded_at": "graded_at",
        },
        default_sort_by="submitted_at",
        default_dir="desc",
        tie_breaker="submission_id",
    )
    def get(self, request: Request, course_id: str) -> Response:
        query = AdminSubmissionsQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        page_req = get_pagination(request)

        result_page = self._service.search_course_submissions_for_admin(
            course_id,
            AdminSubmissionFilterDTO(
                problem_id=data.get("problem_id"),
                user_id=data.get("user_id"),
                status=data.get("status"),
                verdict=data.get("verdict"),
                title=(data.get("title") or "").strip() or None,
                course=(data.get("course") or "").strip() or None,
                chapter=(data.get("chapter") or "").strip() or None,
                subchapter=(data.get("subchapter") or "").strip() or None,
                slug=(data.get("slug") or "").strip() or None,
                username=(data.get("username") or "").strip() or None,
                search=(data.get("search") or "").strip() or None,
                include_source=data.get("include_source", False),
                limit=page_req.limit,
                offset=page_req.offset,
                page_request=page_req,
            ),
        )
        payload = {
            "page": page_req.page,
            "size": page_req.size,
            "page_size": page_req.size,
            "total_count": result_page.total_count,
            "sort_by": page_req.sort_by,
            "dir": page_req.sort_dir,
            "results": result_page.results,
        }
        return Response(
            SubmissionHistoryListResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )


class AdminSubmissionRejudgeController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: RejudgeService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else RejudgeService()

    def get_course_id(self, request: Request) -> str:
        submission_id = self.kwargs.get("submission_id")
        if isinstance(submission_id, int):
            return self._service.resolve_course_id_for_submission(submission_id)
        return ""

    @extend_schema(
        tags=["Admin Submissions"],
        summary="Trigger single submission rejudge (low priority)",
        description="Creates a new low-priority grading run for a single existing submission.",
        request=None,
        responses={
            202: RejudgeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
        examples=[REJUDGE_RESPONSE_EXAMPLE],
    )
    def post(self, request: Request, submission_id: int) -> Response:
        result = self._service.rejudge_submission(submission_id)
        return Response(RejudgeResponseSerializer(result).data, status=status.HTTP_202_ACCEPTED)


class AdminProblemRejudgeController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: RejudgeService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else RejudgeService()

    def get_course_id(self, request: Request) -> str:
        problem_id = self.kwargs.get("problem_id")
        if isinstance(problem_id, int):
            return self._service.resolve_course_id_for_problem(problem_id)
        return ""

    @extend_schema(
        tags=["Admin Submissions"],
        summary="Trigger bulk rejudge for all submissions on a problem (low priority)",
        description="Enqueues low-priority rejudge runs for all submissions on the problem.",
        request=None,
        responses={
            202: BulkRejudgeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
        },
        examples=[BULK_REJUDGE_RESPONSE_EXAMPLE],
    )
    def post(self, request: Request, problem_id: int) -> Response:
        result = self._service.rejudge_problem(problem_id)
        return Response(BulkRejudgeResponseSerializer(result).data, status=status.HTTP_202_ACCEPTED)
