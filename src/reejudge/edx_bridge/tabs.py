from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from web_fragments.fragment import Fragment

from reejudge.core.constants import API_V1_PREFIX
from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import UserLike

try:
    from xmodule.tabs import CourseTab, TabFragmentViewMixin  # type: ignore[import-not-found]
except ImportError:

    class TabFragmentViewMixin:  # type: ignore[no-redef]
        """Fallback mixin mirroring Open edX TabFragmentViewMixin for standalone testing."""

        fragment_view_name: str = ""

    class CourseTab:  # type: ignore[no-redef]
        """Fallback CourseTab mirroring xmodule.tabs.CourseTab for standalone testing."""

        type: str = ""
        title: str = ""
        priority: int = 50
        is_dynamic: bool = True

        def __init__(self, tab_dict: dict[str, Any] | None = None) -> None:
            self.tab_dict = dict(tab_dict or {})

        @classmethod
        def is_enabled(cls, course: object, user: object = None) -> bool:
            del course, user
            return True


def _extract_course_id(course: object) -> str:
    course_id = getattr(course, "id", None)
    return str(course_id) if course_id is not None else ""


class BaseReejudgeCourseTab(TabFragmentViewMixin, CourseTab):
    """Template-method base class for Reejudge Open edX course tabs."""

    is_dynamic = True
    is_default = False
    route_prefix: str = "/oj/courses"

    @classmethod
    def _has_tab_access(cls, user: UserLike, course_id: str) -> bool:
        raise NotImplementedError

    @classmethod
    def is_enabled(cls, course: object, user: UserLike | None = None) -> bool:
        if user is None or not user.is_authenticated:
            return False
        return cls._has_tab_access(user, _extract_course_id(course))

    def _build_spa_url(self, course: object) -> str:
        course_id = _extract_course_id(course)
        return f"{self.route_prefix}/{quote(course_id, safe=':+@')}/submissions"

    @property
    def link_func(self) -> Callable[[object, object], str]:
        def _link_func(course: object, _reverse_func: object = None) -> str:
            return self._build_spa_url(course)

        return _link_func

    def render_to_fragment(self, request: object, course: object, **kwargs: object) -> Fragment:
        del request, kwargs
        course_id = html.escape(_extract_course_id(course))
        safe_title = html.escape(self.title)
        safe_type = html.escape(self.type)
        spa_url = html.escape(self._build_spa_url(course))
        return Fragment(
            f'<div class="reejudge-course-tab" '
            f'data-tab-type="{safe_type}" '
            f'data-course-id="{course_id}" '
            f'data-api-base="/{API_V1_PREFIX}">'
            f"<h2>{safe_title}</h2>"
            f'<p><a href="{spa_url}">Open {safe_title}</a></p>'
            f'<div data-role="reejudge-tab-root"></div>'
            f"</div>"
        )


class OnlineJudgeAdminTab(BaseReejudgeCourseTab):
    """Staff-only course tab hosting Online Judge admin configuration and management."""

    type = "reejudge_admin"
    title = "OJ Admin"
    priority = 55
    route_prefix = "/oj/admin/courses"

    @classmethod
    def _has_tab_access(cls, user: UserLike, course_id: str) -> bool:
        return get_course_access_adapter().is_course_staff(user, course_id)


class OnlineJudgeTab(BaseReejudgeCourseTab):
    """Learner & staff course tab hosting Online Judge submission history and contest scoreboard."""

    type = "reejudge"
    title = "Online Judge"
    priority = 56
    route_prefix = "/oj/courses"

    @classmethod
    def _has_tab_access(cls, user: UserLike, course_id: str) -> bool:
        return get_course_access_adapter().is_enrolled(user, course_id)
