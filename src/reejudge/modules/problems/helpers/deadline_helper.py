from __future__ import annotations

from datetime import datetime

from reejudge.core.helpers.time_helper import to_utc


def resolve_effective_deadline(
    *,
    contest_end_time: datetime | None = None,
    config_due_date: datetime | None = None,
    xblock_due_date: datetime | None = None,
) -> datetime | None:
    """Precedence: active contest end_time -> problem config due_date -> XBlock due."""
    for candidate in (contest_end_time, config_due_date, xblock_due_date):
        if candidate is not None:
            return to_utc(candidate)
    return None


def is_submission_late(
    submitted_at: datetime,
    effective_deadline: datetime | None,
) -> bool:
    if effective_deadline is None:
        return False
    return to_utc(submitted_at) > to_utc(effective_deadline)
