from __future__ import annotations

from typing import Generic, TypeVar

from rest_framework.request import Request

from reejudge.core.permissions import IsCourseStaff, IsEnrolledOrStaff
from reejudge.core.views import ReejudgeAPIView

TService = TypeVar("TService")


class BaseCourseContestController(ReejudgeAPIView, Generic[TService]):
    permission_classes = [IsEnrolledOrStaff]
    service_class: type[TService]

    def __init__(self, service: TService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service: TService = service if service is not None else self.service_class()

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))


class BaseAdminContestController(ReejudgeAPIView, Generic[TService]):
    permission_classes = [IsCourseStaff]
    service_class: type[TService]

    def __init__(self, service: TService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service: TService = service if service is not None else self.service_class()

    def get_course_id(self, request: Request) -> str:
        del request
        contest_id = self.kwargs.get("contest_id")
        if isinstance(contest_id, int):
            return str(self._service.resolve_course_id(contest_id))  # type: ignore[attr-defined]
        return str(self.kwargs.get("course_id", ""))
