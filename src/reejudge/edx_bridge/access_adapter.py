from __future__ import annotations

from reejudge.core.interfaces.access_interface import (
    CourseAccessPort,
    StandaloneDjangoAccessAdapter,
    UserLike,
)


class OpenEdxCourseAccessAdapter:
    """CourseAccessPort delegating RBAC checks to Open edX CourseEnrollment & has_access."""

    def __init__(self, *, fallback_adapter: CourseAccessPort | None = None) -> None:
        self._fallback_adapter: CourseAccessPort = (
            fallback_adapter if fallback_adapter is not None else StandaloneDjangoAccessAdapter()
        )

    def is_enrolled(self, user: UserLike, course_id: str) -> bool:
        if not user.is_authenticated:
            return False
        if self.is_course_staff(user, course_id):
            return True
        if not course_id:
            return False

        try:
            from common.djangoapps.student.models import (  # type: ignore[import-not-found]
                CourseEnrollment,
            )
            from opaque_keys import InvalidKeyError  # type: ignore[import-not-found]
            from opaque_keys.edx.keys import CourseKey  # type: ignore[import-not-found]
        except ImportError:
            return self._fallback_adapter.is_enrolled(user, course_id)

        try:
            course_key = CourseKey.from_string(course_id)
        except (InvalidKeyError, ValueError):
            return False
        return bool(CourseEnrollment.is_enrolled(user, course_key))

    def is_course_staff(self, user: UserLike, course_id: str) -> bool:
        if not user.is_authenticated:
            return False
        if user.is_staff or user.is_superuser:
            return True
        if not course_id:
            return False

        try:
            from lms.djangoapps.courseware.access import (  # type: ignore[import-not-found]
                has_access,
            )
            from opaque_keys import InvalidKeyError  # type: ignore[import-not-found]
            from opaque_keys.edx.keys import CourseKey  # type: ignore[import-not-found]
        except ImportError:
            return self._fallback_adapter.is_course_staff(user, course_id)

        try:
            course_key = CourseKey.from_string(course_id)
        except (InvalidKeyError, ValueError):
            return False
        return bool(has_access(user, "staff", course_key))
