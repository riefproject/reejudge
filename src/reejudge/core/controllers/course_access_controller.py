from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.controllers.responses import CourseAccessResponseSerializer
from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import CourseAccessPort
from reejudge.core.permissions.rbac_permissions import IsEnrolledOrStaff
from reejudge.core.views import ReejudgeAPIView


class CourseAccessController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(
        self,
        access_port: CourseAccessPort | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._access_port: CourseAccessPort | None = access_port

    def get_course_id(self, request: Request) -> str:
        del request
        course_id = self.kwargs.get("course_id")
        return str(course_id) if course_id else ""

    @extend_schema(
        tags=["Course Access"],
        summary="Get current user access flags for a course",
        description=(
            "Returns UI-gating access flags (is_enrolled, is_course_staff) for the "
            "authenticated user in the specified course. Authorization is always enforced "
            "independently on every protected endpoint."
        ),
        responses={
            200: CourseAccessResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str) -> Response:
        access_port = self._access_port or get_course_access_adapter()
        is_course_staff = access_port.is_course_staff(request.user, course_id)
        is_enrolled = is_course_staff or access_port.is_enrolled(request.user, course_id)
        payload = {
            "course_id": course_id,
            "is_enrolled": is_enrolled,
            "is_course_staff": is_course_staff,
        }
        response = Response(
            CourseAccessResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )
        response["Cache-Control"] = "private, no-store"
        return response
