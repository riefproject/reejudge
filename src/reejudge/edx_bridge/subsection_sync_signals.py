from __future__ import annotations

import logging

from reejudge.edx_bridge.subsection_sync_store import is_course_sync_suppressed

logger = logging.getLogger(__name__)


def handle_course_published(
    sender: object,
    course_key: object = None,
    **kwargs: object,
) -> None:
    del sender, kwargs
    if course_key is None:
        return
    course_id = str(course_key)
    if not course_id or is_course_sync_suppressed(course_id):
        return
    try:
        from reejudge.modules.contests.services import ContestService

        ContestService().sync_course_bound_contests(course_id)
    except Exception:
        logger.warning(
            "Failed syncing bound contests on course_published for %s.",
            course_id,
            exc_info=True,
        )


def connect_subsection_sync_signals() -> bool:
    try:
        from xmodule.modulestore.django import SignalHandler  # type: ignore[import-not-found]
    except ImportError:
        return False

    SignalHandler.course_published.connect(
        handle_course_published,
        dispatch_uid="reejudge_sync_bound_contests_on_publish",
    )
    return True
