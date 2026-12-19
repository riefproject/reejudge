from __future__ import annotations

from datetime import UTC, datetime

from reejudge.modules.problems.helpers import (
    is_submission_late,
    resolve_effective_deadline,
)


def test_deadline_precedence_prefers_contest_over_config_over_xblock() -> None:
    contest_end = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    config_due = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
    xblock_due = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)

    assert (
        resolve_effective_deadline(
            contest_end_time=contest_end,
            config_due_date=config_due,
            xblock_due_date=xblock_due,
        )
        == contest_end
    )
    assert (
        resolve_effective_deadline(
            contest_end_time=None,
            config_due_date=config_due,
            xblock_due_date=xblock_due,
        )
        == config_due
    )
    assert (
        resolve_effective_deadline(
            contest_end_time=None,
            config_due_date=None,
            xblock_due_date=xblock_due,
        )
        == xblock_due
    )
    assert resolve_effective_deadline() is None


def test_is_submission_late_exact_boundary_is_on_time() -> None:
    deadline = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)

    assert is_submission_late(datetime(2026, 12, 20, 9, 59, 59, tzinfo=UTC), deadline) is False
    assert is_submission_late(deadline, deadline) is False
    assert is_submission_late(datetime(2026, 12, 20, 10, 0, 1, tzinfo=UTC), deadline) is True
    assert is_submission_late(datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC), None) is False
