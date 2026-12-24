from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.permissions.rbac_permissions import IsCourseStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.edx_bridge.statement_store import OpenEdxStatementStore
from reejudge.modules.problems.controllers.requests.problem_config_request import (
    CourseHtmlBlocksQuerySerializer,
)
from reejudge.modules.problems.controllers.responses import (
    CourseHtmlBlocksResponseSerializer,
    ErrorEnvelopeResponseSerializer,
)
from reejudge.modules.problems.services import ProblemConfigService


class AdminCourseHtmlBlocksController(ReejudgeAPIView):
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
            else ProblemConfigService(statement_store=OpenEdxStatementStore())
        )

    def get_course_id(self, request: Request) -> str:
        del request
        course_id = self.kwargs.get("course_id")
        return str(course_id) if course_id else ""

    @extend_schema(
        tags=["Admin Problems"],
        summary="List HTML statement blocks available in a course or problem sequence",
        description=(
            "Returns HTML/Text XBlocks from the course modulestore along with whether each block "
            "is currently linked to an Online Judge problem. When problem_id is provided, results "
            "are scoped to HTML blocks inside the same Open edX sequence (subsection)."
        ),
        parameters=[CourseHtmlBlocksQuerySerializer],
        responses={
            200: CourseHtmlBlocksResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str) -> Response:
        query_serializer = CourseHtmlBlocksQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        problem_id = query_serializer.validated_data.get("problem_id")
        blocks = self._service.list_course_html_blocks(course_id, problem_id=problem_id)
        payload = {"course_id": course_id, "blocks": blocks}
        return Response(
            CourseHtmlBlocksResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )
