from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

from rest_framework.request import Request
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from reejudge.core.host_registry import register_course_access_adapter, reset_host_registry
from reejudge.core.interfaces import StandaloneDjangoAccessAdapter
from reejudge.core.permissions import (
    IsCourseStaff,
    IsEnrolledOrStaff,
    IsSubmissionOwnerOrStaff,
)
from reejudge.edx_bridge.access_adapter import OpenEdxCourseAccessAdapter


@dataclass
class _StubUser:
    id: int | None
    is_authenticated: bool
    is_staff: bool = False
    is_superuser: bool = False
    enrolled_course_ids: set[str] | None = None
    staff_course_ids: set[str] = field(default_factory=set)


def _make_request(user: _StubUser) -> Request:
    factory = APIRequestFactory()
    django_request = factory.get("/api/reejudge/v1/test/")
    drf_request = Request(django_request)
    drf_request._user = user  # noqa: SLF001
    return drf_request


def _make_view(course_id: str = "course-v1:Org+CS101+2026") -> APIView:
    view = APIView()
    view.kwargs = {"course_id": course_id}
    return view


def test_is_enrolled_or_staff_allows_enrolled_and_staff_blocks_outsider() -> None:
    perm = IsEnrolledOrStaff()
    view = _make_view("course-1")

    anonymous = _StubUser(id=None, is_authenticated=False)
    enrolled = _StubUser(id=1, is_authenticated=True, enrolled_course_ids={"course-1"})
    outsider = _StubUser(id=2, is_authenticated=True, enrolled_course_ids={"course-other"})
    staff = _StubUser(id=3, is_authenticated=True, is_staff=True, enrolled_course_ids=set())

    assert perm.has_permission(_make_request(anonymous), view) is False
    assert perm.has_permission(_make_request(enrolled), view) is True
    assert perm.has_permission(_make_request(outsider), view) is False
    assert perm.has_permission(_make_request(staff), view) is True


def test_is_course_staff_allows_global_or_course_staff_only() -> None:
    perm = IsCourseStaff()
    view = _make_view("course-1")

    learner = _StubUser(id=1, is_authenticated=True, enrolled_course_ids={"course-1"})
    course_staff = _StubUser(id=2, is_authenticated=True, staff_course_ids={"course-1"})
    global_staff = _StubUser(id=3, is_authenticated=True, is_staff=True)

    assert perm.has_permission(_make_request(learner), view) is False
    assert perm.has_permission(_make_request(course_staff), view) is True
    assert perm.has_permission(_make_request(global_staff), view) is True


def test_is_submission_owner_or_staff_enforces_object_ownership() -> None:
    perm = IsSubmissionOwnerOrStaff()
    view = _make_view("course-1")
    submission = SimpleNamespace(user_id=10, course_id="course-1")

    owner = _StubUser(id=10, is_authenticated=True)
    other = _StubUser(id=11, is_authenticated=True)
    staff = _StubUser(id=99, is_authenticated=True, is_staff=True)

    assert perm.has_object_permission(_make_request(owner), view, submission) is True
    assert perm.has_object_permission(_make_request(other), view, submission) is False
    assert perm.has_object_permission(_make_request(staff), view, submission) is True


def test_access_adapter_handles_empty_course_id_without_parsing() -> None:
    for adapter in (StandaloneDjangoAccessAdapter(), OpenEdxCourseAccessAdapter()):
        learner = _StubUser(id=1, is_authenticated=True)

        assert adapter.is_course_staff(learner, "") is False
        assert adapter.is_enrolled(learner, "") is False


def test_permissions_pick_up_runtime_registered_course_access_adapter() -> None:
    class _DenyAllAccessAdapter:
        def is_enrolled(self, user: object, course_id: str) -> bool:
            return False

        def is_course_staff(self, user: object, course_id: str) -> bool:
            return False

    staff = _StubUser(id=3, is_authenticated=True, is_staff=True)
    view = _make_view("course-1")
    try:
        register_course_access_adapter(_DenyAllAccessAdapter())
        assert IsCourseStaff().has_permission(_make_request(staff), view) is False
        assert IsEnrolledOrStaff().has_permission(_make_request(staff), view) is False
    finally:
        reset_host_registry()

    assert IsCourseStaff().has_permission(_make_request(staff), view) is True
