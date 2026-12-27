from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import datetime
from typing import Any, Protocol

from reejudge.core.helpers.time_helper import to_utc
from reejudge.modules.contests.helpers.subsection_binding_helper import detect_exam_signals
from reejudge.modules.contests.interfaces import SubsectionSnapshotDTO

logger = logging.getLogger(__name__)

_SYNC_GUARD_LOCK = threading.Lock()
_SUPPRESSED_COURSES_UNTIL: dict[str, float] = {}
_SYNC_GUARD_TTL_SECONDS = 10.0

_ALLOWED_KEYS_CACHE_LOCK = threading.Lock()
_ALLOWED_KEYS_CACHE: dict[tuple[str | None, tuple[str, ...]], tuple[float, frozenset[str]]] = {}
_ALLOWED_KEYS_CACHE_TTL_SECONDS = 30.0


def mark_course_sync_suppressed(
    course_id: str,
    ttl_seconds: float = _SYNC_GUARD_TTL_SECONDS,
) -> None:
    expires_at = time.monotonic() + ttl_seconds
    with _SYNC_GUARD_LOCK:
        _SUPPRESSED_COURSES_UNTIL[course_id] = expires_at


def is_course_sync_suppressed(course_id: str) -> bool:
    now = time.monotonic()
    with _SYNC_GUARD_LOCK:
        expires_at = _SUPPRESSED_COURSES_UNTIL.get(course_id)
        if expires_at is None:
            return False
        if now >= expires_at:
            _SUPPRESSED_COURSES_UNTIL.pop(course_id, None)
            return False
        return True


@contextmanager
def suppress_course_sync(course_id: str) -> Iterable[None]:
    mark_course_sync_suppressed(course_id)
    try:
        yield
    finally:
        mark_course_sync_suppressed(course_id, ttl_seconds=2.0)


class _SubsectionModulestoreLike(Protocol):
    def get_course(self, course_key: object) -> object | None: ...

    def get_item(self, usage_key: object) -> object: ...

    def get_parent_location(self, usage_key: object) -> object | None: ...

    def update_item(self, item: object, user_id: object) -> object: ...

    def publish(self, usage_key: object, user_id: object) -> object: ...


def _default_modulestore() -> _SubsectionModulestoreLike | None:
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
    store: _SubsectionModulestoreLike,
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


def _resolve_actor_user_id(user_id: int | None) -> object:
    if user_id is not None:
        return int(user_id)
    try:
        from xmodule.modulestore import ModuleStoreEnum  # type: ignore[import-not-found]

        return ModuleStoreEnum.UserID.mgmt_command
    except ImportError:
        return 0


def _collect_all_descendant_usage_keys(block: object) -> set[str]:
    keys: set[str] = set()
    loc = getattr(block, "location", None)
    if loc is not None:
        keys.add(str(loc))
    get_children = getattr(block, "get_children", None)
    if not callable(get_children):
        return keys
    for child in get_children():
        keys.update(_collect_all_descendant_usage_keys(child))
    return keys


def _collect_reejudge_usage_keys(block: object) -> list[str]:
    results: list[str] = []
    get_children = getattr(block, "get_children", None)
    if not callable(get_children):
        return results
    for child in get_children():
        loc = getattr(child, "location", None)
        if loc is None:
            continue
        block_type = str(getattr(loc, "block_type", "") or getattr(loc, "category", ""))
        loc_str = str(loc)
        if block_type == "reejudge" or "+type@reejudge+" in loc_str:
            results.append(loc_str)
        else:
            results.extend(_collect_reejudge_usage_keys(child))
    return results


def _normalize_dt(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return to_utc(value)
    return None


def _build_snapshot(
    seq: object,
    *,
    course_id: str,
    chapter_title: str,
) -> SubsectionSnapshotDTO:
    location = getattr(seq, "location", "")
    format_name = str(getattr(seq, "format", "") or "").strip()
    is_time_limited = bool(getattr(seq, "is_time_limited", False))
    is_proctored_exam = bool(getattr(seq, "is_proctored_exam", False))
    is_practice_exam = bool(getattr(seq, "is_practice_exam", False))
    hide_after_due = bool(getattr(seq, "hide_after_due", False))
    raw_limit = getattr(seq, "default_time_limit_minutes", None)
    default_time_limit_minutes = int(raw_limit) if isinstance(raw_limit, int) else None
    is_exam_like, exam_signals = detect_exam_signals(
        format_name=format_name,
        is_time_limited=is_time_limited,
        is_proctored_exam=is_proctored_exam,
        is_practice_exam=is_practice_exam,
        hide_after_due=hide_after_due,
    )
    problem_usage_keys = tuple(dict.fromkeys(_collect_reejudge_usage_keys(seq)))
    return SubsectionSnapshotDTO(
        usage_key=str(location),
        course_id=course_id,
        chapter_title=chapter_title,
        display_name=str(getattr(seq, "display_name", "") or "").strip(),
        format=format_name,
        graded=bool(getattr(seq, "graded", False)),
        start=_normalize_dt(getattr(seq, "start", None)),
        due=_normalize_dt(getattr(seq, "due", None)),
        is_time_limited=is_time_limited,
        default_time_limit_minutes=default_time_limit_minutes,
        is_proctored_exam=is_proctored_exam,
        is_practice_exam=is_practice_exam,
        hide_after_due=hide_after_due,
        is_exam_like=is_exam_like,
        exam_signals=exam_signals,
        problem_usage_keys=problem_usage_keys,
    )


class OpenEdxSubsectionSyncStore:
    """CourseSubsectionSyncPort adapter reading/writing Open edX Sequential subsections."""

    def __init__(
        self,
        *,
        store_provider: Callable[[], _SubsectionModulestoreLike | None] | None = None,
        course_key_parser: Callable[[str], object | None] | None = None,
        usage_key_parser: Callable[[str], object | None] | None = None,
    ) -> None:
        self._get_store = store_provider or _default_modulestore
        self._parse_course_key = course_key_parser or _parse_course_key
        self._parse_usage_key = usage_key_parser or _parse_usage_key

    def list_course_subsections(self, course_id: str) -> list[SubsectionSnapshotDTO]:
        store = self._get_store()
        if store is None:
            return []
        course_key = self._parse_course_key(course_id)
        if course_key is None:
            return []

        try:
            with _draft_branch_context(store, course_key):
                course = store.get_course(course_key)
                if course is None:
                    return []
                snapshots: list[SubsectionSnapshotDTO] = []
                for chapter in getattr(course, "get_children", list)():
                    chapter_title = str(getattr(chapter, "display_name", "") or "").strip()
                    for seq in getattr(chapter, "get_children", list)():
                        snap = _build_snapshot(
                            seq,
                            course_id=course_id,
                            chapter_title=chapter_title,
                        )
                        if snap.problem_usage_keys:
                            snapshots.append(snap)
                return snapshots
        except Exception:
            logger.warning(
                "Failed listing subsections for course %s from modulestore.",
                course_id,
                exc_info=True,
            )
            return []

    def get_subsection_snapshot(
        self,
        subsection_usage_key: str,
    ) -> SubsectionSnapshotDTO | None:
        store = self._get_store()
        if store is None:
            return None
        parsed_key = self._parse_usage_key(subsection_usage_key)
        if parsed_key is None:
            return None
        course_key = getattr(parsed_key, "course_key", None)
        try:
            with _draft_branch_context(store, course_key):
                seq = store.get_item(parsed_key)
                if seq is None:
                    return None
                chapter_title = self._resolve_parent_display_name(store, seq)
                resolved_course_id = str(course_key) if course_key is not None else ""
                return _build_snapshot(
                    seq,
                    course_id=resolved_course_id,
                    chapter_title=chapter_title,
                )
        except Exception:
            logger.warning(
                "Failed loading subsection snapshot for %s.",
                subsection_usage_key,
                exc_info=True,
            )
            return None

    def get_subsection_for_problem(
        self,
        problem_usage_key: str,
    ) -> SubsectionSnapshotDTO | None:
        store = self._get_store()
        if store is None:
            return None
        parsed_key = self._parse_usage_key(problem_usage_key)
        if parsed_key is None:
            return None
        course_key = getattr(parsed_key, "course_key", None)
        get_parent = getattr(store, "get_parent_location", None)
        if not callable(get_parent):
            return None
        try:
            with _draft_branch_context(store, course_key):
                current: Any = parsed_key
                for _ in range(5):
                    parent_loc = get_parent(current)
                    if parent_loc is None:
                        return None
                    block_type = str(
                        getattr(parent_loc, "block_type", "")
                        or getattr(parent_loc, "category", "")
                    )
                    loc_str = str(parent_loc)
                    if block_type == "sequential" or "+type@sequential+" in loc_str:
                        seq = store.get_item(parent_loc)
                        if seq is None:
                            return None
                        chapter_title = self._resolve_parent_display_name(store, seq)
                        resolved_course_id = str(course_key) if course_key is not None else ""
                        return _build_snapshot(
                            seq,
                            course_id=resolved_course_id,
                            chapter_title=chapter_title,
                        )
                    current = parent_loc
        except Exception:
            logger.debug(
                "Could not resolve parent subsection for problem %s.",
                problem_usage_key,
                exc_info=True,
            )
        return None

    def update_subsection_schedule(
        self,
        subsection_usage_key: str,
        *,
        start: datetime,
        due: datetime,
        user_id: int | None = None,
    ) -> bool:
        store = self._get_store()
        if store is None:
            return False
        parsed_key = self._parse_usage_key(subsection_usage_key)
        if parsed_key is None:
            return False
        course_key = getattr(parsed_key, "course_key", None)
        course_id = str(course_key) if course_key is not None else ""
        start_utc = to_utc(start)
        due_utc = to_utc(due)
        actor = _resolve_actor_user_id(user_id)

        with _draft_branch_context(store, course_key):
            seq: Any = store.get_item(parsed_key)
            if seq is None:
                return False
            current_start = _normalize_dt(getattr(seq, "start", None))
            current_due = _normalize_dt(getattr(seq, "due", None))
            if current_start == start_utc and current_due == due_utc:
                return False

            seq.start = start_utc
            seq.due = due_utc
            with suppress_course_sync(course_id):
                store.update_item(seq, actor)
                store.publish(getattr(seq, "location", parsed_key), actor)
            return True

    def collect_allowed_usage_keys(
        self,
        subsection_usage_key: str | None,
        problem_usage_keys: Sequence[str] = (),
        *,
        use_cache: bool = True,
    ) -> frozenset[str]:
        normalized_sub = (subsection_usage_key or "").strip() or None
        normalized_probs = tuple(sorted({uk.strip() for uk in problem_usage_keys if uk.strip()}))
        cache_key = (normalized_sub, normalized_probs)

        if use_cache:
            now_mono = time.monotonic()
            with _ALLOWED_KEYS_CACHE_LOCK:
                cached = _ALLOWED_KEYS_CACHE.get(cache_key)
                if cached is not None and now_mono < cached[0]:
                    return cached[1]

        allowed: set[str] = set(normalized_probs)
        if normalized_sub is not None:
            allowed.add(normalized_sub)

        store = self._get_store()
        if store is not None:
            if normalized_sub is not None:
                parsed_sub = self._parse_usage_key(normalized_sub)
                if parsed_sub is not None:
                    course_key = getattr(parsed_sub, "course_key", None)
                    try:
                        with _draft_branch_context(store, course_key):
                            seq = store.get_item(parsed_sub)
                            if seq is not None:
                                allowed.update(_collect_all_descendant_usage_keys(seq))
                    except Exception:
                        logger.debug(
                            "Could not expand allowed keys for subsection %s.",
                            normalized_sub,
                            exc_info=True,
                        )
            else:
                get_parent = getattr(store, "get_parent_location", None)
                if callable(get_parent):
                    for uk in normalized_probs:
                        parsed_prob = self._parse_usage_key(uk)
                        if parsed_prob is None:
                            continue
                        course_key = getattr(parsed_prob, "course_key", None)
                        try:
                            with _draft_branch_context(store, course_key):
                                cur: Any = parsed_prob
                                for _ in range(3):
                                    parent = get_parent(cur)
                                    if parent is None:
                                        break
                                    allowed.add(str(parent))
                                    btype = str(
                                        getattr(parent, "block_type", "")
                                        or getattr(parent, "category", "")
                                    )
                                    if btype == "sequential" or "+type@sequential+" in str(parent):
                                        break
                                    cur = parent
                        except Exception:
                            logger.debug(
                                "Could not expand ancestor keys for problem %s.",
                                uk,
                                exc_info=True,
                            )

        result = frozenset(allowed)
        if use_cache:
            with _ALLOWED_KEYS_CACHE_LOCK:
                _ALLOWED_KEYS_CACHE[cache_key] = (
                    time.monotonic() + _ALLOWED_KEYS_CACHE_TTL_SECONDS,
                    result,
                )
        return result

    @staticmethod
    def _resolve_parent_display_name(
        store: _SubsectionModulestoreLike,
        seq: object,
    ) -> str:
        get_parent = getattr(store, "get_parent_location", None)
        loc = getattr(seq, "location", None)
        if not callable(get_parent) or loc is None:
            return ""
        try:
            parent_loc = get_parent(loc)
            if parent_loc is None:
                return ""
            parent = store.get_item(parent_loc)
            return str(getattr(parent, "display_name", "") or "").strip()
        except Exception:
            return ""
