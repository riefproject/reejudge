from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from typing import Protocol

from reejudge.modules.problems.dtos.directory_dto import CourseProblemBlockDTO


class _ModulestoreLike(Protocol):
    def get_items(
        self,
        course_key: object,
        *,
        qualifiers: dict[str, str] | None = None,
    ) -> Iterable[object]: ...

    def get_item(self, usage_key: object) -> object: ...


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


logger = logging.getLogger(__name__)


class OpenEdxProblemDirectoryStore:
    """ProblemDirectoryStorePort adapter discovering Reejudge XBlocks from Open edX modulestore."""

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

    def list_course_problem_blocks(self, course_id: str) -> list[CourseProblemBlockDTO]:
        store = self._get_store()
        if store is None:
            return []
        course_key = self._parse_course_key(course_id)
        if course_key is None:
            return []

        try:
            with _draft_branch_context(store, course_key):
                items = store.get_items(course_key, qualifiers={"category": "reejudge"})
                blocks: list[CourseProblemBlockDTO] = []
                for item in items:
                    location = getattr(item, "location", None)
                    if location is None:
                        continue
                    blocks.append(self._build_block_dto(store, item, location, course_id))
                return blocks
        except Exception:
            logger.warning(
                "Failed to list Reejudge blocks for course %s from modulestore.",
                course_id,
                exc_info=True,
            )
            return []

    def get_problem_block_metadata(self, usage_key: str) -> CourseProblemBlockDTO | None:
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
                location = getattr(item, "location", parsed_key)
                resolved_course = str(course_key) if course_key is not None else ""
                return self._build_block_dto(store, item, location, resolved_course)
        except Exception:
            return None

    def _build_block_dto(
        self,
        store: _ModulestoreLike,
        item: object,
        location: object,
        fallback_course_id: str,
    ) -> CourseProblemBlockDTO:
        course_key = getattr(location, "course_key", None)
        course_id = str(course_key) if course_key is not None else fallback_course_id
        slug = str(getattr(item, "problem_slug", "") or "").strip() or "problem"
        title = str(getattr(item, "display_name", "") or "").strip() or slug
        chapter, subchapter = self._resolve_hierarchy_display_names(store, location)
        return CourseProblemBlockDTO(
            usage_key=str(location),
            course_id=course_id,
            slug=slug,
            title=title,
            chapter=chapter,
            subchapter=subchapter,
        )

    @staticmethod
    def _resolve_hierarchy_display_names(
        store: _ModulestoreLike,
        location: object,
    ) -> tuple[str, str]:
        get_parent = getattr(store, "get_parent_location", None)
        if not callable(get_parent):
            return "", ""
        current = location
        fallback_name = ""
        subchapter_name = ""
        for _ in range(5):
            try:
                parent_loc = get_parent(current)
            except Exception:
                break
            if parent_loc is None:
                break
            block_type = str(
                getattr(parent_loc, "block_type", "") or getattr(parent_loc, "category", "")
            )
            loc_str = str(parent_loc)
            try:
                parent_item = store.get_item(parent_loc)
                parent_name = str(getattr(parent_item, "display_name", "") or "").strip()
            except Exception:
                parent_name = ""
            if parent_name and not fallback_name:
                fallback_name = parent_name
            if (
                block_type == "sequential" or "+type@sequential+" in loc_str
            ) and not subchapter_name:
                subchapter_name = parent_name
            if block_type == "chapter" or "+type@chapter+" in loc_str:
                return (parent_name or fallback_name), subchapter_name
            current = parent_loc
        return fallback_name, subchapter_name
