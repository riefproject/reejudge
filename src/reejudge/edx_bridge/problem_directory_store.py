from __future__ import annotations

import logging
from collections.abc import Callable

from reejudge.edx_bridge.statement_store import (
    _default_modulestore,
    _draft_branch_context,
    _ModulestoreLike,
    _parse_course_key,
    _parse_usage_key,
)
from reejudge.modules.problems.dtos.directory_dto import CourseProblemBlockDTO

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
        chapter = self._resolve_chapter_display_name(store, location)
        return CourseProblemBlockDTO(
            usage_key=str(location),
            course_id=course_id,
            slug=slug,
            title=title,
            chapter=chapter,
        )

    @staticmethod
    def _resolve_chapter_display_name(store: _ModulestoreLike, location: object) -> str:
        get_parent = getattr(store, "get_parent_location", None)
        if not callable(get_parent):
            return ""
        current = location
        fallback_name = ""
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
            try:
                parent_item = store.get_item(parent_loc)
                parent_name = str(getattr(parent_item, "display_name", "") or "").strip()
            except Exception:
                parent_name = ""
            if parent_name and not fallback_name:
                fallback_name = parent_name
            if block_type == "chapter" or "+type@chapter+" in str(parent_loc):
                return parent_name or fallback_name
            current = parent_loc
        return fallback_name
