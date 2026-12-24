from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from typing import Protocol

from reejudge.modules.problems.dtos.statement_dto import (
    CourseHtmlBlockDTO,
    ResolvedStatementDTO,
)

logger = logging.getLogger(__name__)


class _ModulestoreLike(Protocol):
    def get_items(
        self,
        course_key: object,
        *,
        qualifiers: dict[str, str] | None = None,
    ) -> Iterable[object]: ...

    def get_item(self, usage_key: object) -> object: ...

    def update_item(self, item: object, user_id: int) -> object: ...


def _default_modulestore() -> _ModulestoreLike | None:
    try:
        from xmodule.modulestore.django import modulestore  # type: ignore[import-not-found]
    except ImportError:
        return None
    return modulestore()  # type: ignore[no-any-return]


def _parse_course_key(course_id: str) -> object | None:
    try:
        from opaque_keys.edx.keys import CourseKey  # type: ignore[import-not-found]
    except ImportError:
        return course_id
    try:
        return CourseKey.from_string(course_id)
    except Exception:
        return None


def _parse_usage_key(usage_key: str) -> object | None:
    try:
        from opaque_keys.edx.keys import UsageKey  # type: ignore[import-not-found]
    except ImportError:
        return usage_key
    try:
        return UsageKey.from_string(usage_key)
    except Exception:
        return None


def _draft_branch_context(
    store: _ModulestoreLike,
    course_key: object | None,
) -> AbstractContextManager[object]:
    branch_setting = getattr(store, "branch_setting", None)
    if course_key is None or not callable(branch_setting):
        return nullcontext()
    try:
        from xmodule.modulestore import ModuleStoreEnum  # type: ignore[import-not-found]

        branch: object = ModuleStoreEnum.Branch.draft_preferred
    except ImportError:
        branch = "draft-preferred"
    return branch_setting(branch, course_key)  # type: ignore[no-any-return]


class OpenEdxStatementStore:
    """StatementStorePort adapter backed by Open edX modulestore with safe standalone fallback."""

    def __init__(
        self,
        *,
        store_provider: Callable[[], _ModulestoreLike | None] | None = None,
        course_key_parser: Callable[[str], object | None] | None = None,
        usage_key_parser: Callable[[str], object | None] | None = None,
    ) -> None:
        self._get_store = store_provider or _default_modulestore
        self._parse_course_key = course_key_parser or _parse_course_key
        self._parse_usage_key = usage_key_parser or _parse_usage_key

    def list_course_html_blocks(self, course_id: str) -> list[CourseHtmlBlockDTO]:
        store = self._get_store()
        if store is None:
            return []
        course_key = self._parse_course_key(course_id)
        if course_key is None:
            return []

        try:
            with _draft_branch_context(store, course_key):
                items = store.get_items(course_key, qualifiers={"category": "html"})
                result: list[CourseHtmlBlockDTO] = []
                for item in items:
                    location = getattr(item, "location", None)
                    if location is None:
                        continue
                    parent_name = self._resolve_parent_display_name(store, location)
                    result.append(
                        CourseHtmlBlockDTO(
                            usage_key=str(location),
                            display_name=str(getattr(item, "display_name", "") or "Text"),
                            parent_display_name=parent_name,
                            visible_to_staff_only=bool(
                                getattr(item, "visible_to_staff_only", False)
                            ),
                        )
                    )
                return result
        except Exception:
            logger.warning(
                "Failed to list HTML blocks for course %s from modulestore.",
                course_id,
                exc_info=True,
            )
            return []

    def get_html_block(self, usage_key: str) -> ResolvedStatementDTO | None:
        store = self._get_store()
        if store is None:
            return None
        parsed_key = self._parse_usage_key(usage_key)
        if parsed_key is None:
            return None

        try:
            course_key = getattr(parsed_key, "course_key", None)
            with _draft_branch_context(store, course_key):
                item = store.get_item(parsed_key)
                if item is None:
                    return None
                return ResolvedStatementDTO(
                    usage_key=str(getattr(item, "location", usage_key)),
                    display_name=str(getattr(item, "display_name", "") or "Text"),
                    html_content=str(getattr(item, "data", "") or ""),
                    visible_to_staff_only=bool(getattr(item, "visible_to_staff_only", False)),
                )
        except Exception:
            return None

    def set_staff_only_visibility(
        self,
        usage_key: str,
        *,
        visible_to_staff_only: bool,
        actor_user_id: int,
    ) -> bool:
        store = self._get_store()
        if store is None:
            return False
        parsed_key = self._parse_usage_key(usage_key)
        if parsed_key is None:
            return False

        try:
            course_key = getattr(parsed_key, "course_key", None)
            with _draft_branch_context(store, course_key):
                item = store.get_item(parsed_key)
                if item is None:
                    return False
                item.visible_to_staff_only = bool(visible_to_staff_only)  # type: ignore[attr-defined]
                store.update_item(item, actor_user_id)
                publish_fn = getattr(store, "publish", None)
                location = getattr(item, "location", parsed_key)
                if callable(publish_fn):
                    publish_fn(location, actor_user_id)
                return True
        except Exception:
            logger.warning(
                "Failed to update visible_to_staff_only=%s for %s.",
                visible_to_staff_only,
                usage_key,
                exc_info=True,
            )
            return False

    @staticmethod
    def _resolve_parent_display_name(store: _ModulestoreLike, location: object) -> str:
        get_parent = getattr(store, "get_parent_location", None)
        if not callable(get_parent):
            return ""
        try:
            parent_loc = get_parent(location)
            if parent_loc is None:
                return ""
            parent = store.get_item(parent_loc)
            return str(getattr(parent, "display_name", "") or "")
        except Exception:
            return ""
