from __future__ import annotations

from typing import Protocol


class UserLike(Protocol):
    id: int | None
    is_authenticated: bool
    is_staff: bool
    is_superuser: bool


class CourseAccessPort(Protocol):
    def is_enrolled(self, user: UserLike, course_id: str) -> bool: ...

    def is_course_staff(self, user: UserLike, course_id: str) -> bool: ...


class StandaloneDjangoAccessAdapter:
    """Default CourseAccessPort using Django staff flags and optional course sets."""

    def is_enrolled(self, user: UserLike, course_id: str) -> bool:
        if not user.is_authenticated:
            return False
        if self.is_course_staff(user, course_id):
            return True
        if not course_id:
            return False

        enrolled_courses: set[str] | None = getattr(user, "enrolled_course_ids", None)
        if enrolled_courses is not None:
            return course_id in enrolled_courses
        return True

    def is_course_staff(self, user: UserLike, course_id: str) -> bool:
        if not user.is_authenticated:
            return False
        if user.is_staff or user.is_superuser:
            return True
        if not course_id:
            return False

        staff_courses: set[str] = getattr(user, "staff_course_ids", set())
        return course_id in staff_courses
