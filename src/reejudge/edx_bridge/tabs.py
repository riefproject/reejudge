from __future__ import annotations

import html
from typing import Any

from web_fragments.fragment import Fragment

from reejudge.core.constants import API_V1_PREFIX
from reejudge.core.interfaces.access_interface import OpenEdxOrDjangoAccessAdapter, UserLike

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


_access_adapter = OpenEdxOrDjangoAccessAdapter()


def _extract_course_id(course: object) -> str:
    course_id = getattr(course, "id", None)
    return str(course_id) if course_id is not None else ""


def _build_tab_shell_fragment(*, tab_type: str, title: str, course_id: str) -> Fragment:
    safe_course = html.escape(course_id)
    safe_title = html.escape(title)
    return Fragment(
        f'<div class="reejudge-course-tab" '
        f'data-tab-type="{html.escape(tab_type)}" '
        f'data-course-id="{safe_course}" '
        f'data-api-base="/{API_V1_PREFIX}">'
        f"<h2>{safe_title}</h2>"
        f'<div data-role="reejudge-tab-root"></div>'
        f"</div>"
    )


class OnlineJudgeAdminTab(TabFragmentViewMixin, CourseTab):
    """Staff-only course tab hosting Online Judge admin configuration and management."""

    type = "reejudge_admin"
    title = "OJ Admin"
    priority = 55
    is_dynamic = True
    is_default = False

    @classmethod
    def is_enabled(cls, course: object, user: UserLike | None = None) -> bool:
        if user is None or not user.is_authenticated:
            return False
        return _access_adapter.is_course_staff(user, _extract_course_id(course))

    def render_to_fragment(self, request: object, course: object, **kwargs: object) -> Fragment:
        del request, kwargs
        return _build_tab_shell_fragment(
            tab_type=self.type,
            title=self.title,
            course_id=_extract_course_id(course),
        )


class OnlineJudgeTab(TabFragmentViewMixin, CourseTab):
    """Learner & staff course tab hosting Online Judge submission history and contest scoreboard."""

    type = "reejudge"
    title = "Online Judge"
    priority = 56
    is_dynamic = True
    is_default = False

    @classmethod
    def is_enabled(cls, course: object, user: UserLike | None = None) -> bool:
        if user is None or not user.is_authenticated:
            return False
        return _access_adapter.is_enrolled(user, _extract_course_id(course))

    def render_to_fragment(self, request: object, course: object, **kwargs: object) -> Fragment:
        del request, kwargs
        return _build_tab_shell_fragment(
            tab_type=self.type,
            title=self.title,
            course_id=_extract_course_id(course),
        )
