from __future__ import annotations

from reejudge.modules.contests.interfaces.subsection_sync_interface import (
    CourseSubsectionSyncPort,
)

_subsection_sync_store: CourseSubsectionSyncPort | None = None


def register_subsection_sync_store(store: CourseSubsectionSyncPort | None) -> None:
    global _subsection_sync_store
    _subsection_sync_store = store


def get_subsection_sync_store() -> CourseSubsectionSyncPort | None:
    return _subsection_sync_store
