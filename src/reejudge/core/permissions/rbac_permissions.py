from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import CourseAccessPort


def _resolve_course_id(request: Request, view: APIView) -> str:
    course_id = view.kwargs.get("course_id") or request.query_params.get("course_id")
    if isinstance(course_id, str) and course_id:
        return course_id
    resolver = getattr(view, "get_course_id", None)
    if callable(resolver):
        resolved = resolver(request)
        if isinstance(resolved, str):
            return resolved
    return ""


class IsEnrolledOrStaff(BasePermission):
    access_port: CourseAccessPort | None = None

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        if user is None or not user.is_authenticated:
            return False
        course_id = _resolve_course_id(request, view)
        if not course_id:
            return True
        port = self.access_port or get_course_access_adapter()
        return port.is_enrolled(user, course_id)


class IsCourseStaff(BasePermission):
    access_port: CourseAccessPort | None = None

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        if user is None or not user.is_authenticated:
            return False
        course_id = _resolve_course_id(request, view)
        port = self.access_port or get_course_access_adapter()
        return port.is_course_staff(user, course_id)


class IsSubmissionOwnerOrStaff(BasePermission):
    access_port: CourseAccessPort | None = None

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        user = request.user
        if user is None or not user.is_authenticated:
            return False
        owner_id = getattr(obj, "user_id", None)
        if owner_id is not None and owner_id == user.id:
            return True
        course_id = getattr(obj, "course_id", "") or _resolve_course_id(request, view)
        port = self.access_port or get_course_access_adapter()
        return port.is_course_staff(user, course_id)
