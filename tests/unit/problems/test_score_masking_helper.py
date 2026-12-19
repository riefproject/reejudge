from __future__ import annotations

from datetime import UTC, datetime

from reejudge.core.enums import ShowCorrectness
from reejudge.modules.problems.helpers import (
    mask_verdict_payload,
    should_mask_correctness,
)


def test_should_mask_correctness_policies_and_staff_bypass() -> None:
    due = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    before_due = datetime(2026, 12, 20, 11, 59, tzinfo=UTC)
    after_due = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)

    assert (
        should_mask_correctness(
            show_correctness=ShowCorrectness.ALWAYS.value,
            due_date=due,
            now=before_due,
            is_staff=False,
        )
        is False
    )
    assert (
        should_mask_correctness(
            show_correctness=ShowCorrectness.NEVER.value,
            due_date=due,
            now=after_due,
            is_staff=False,
        )
        is True
    )
    assert (
        should_mask_correctness(
            show_correctness=ShowCorrectness.NEVER.value,
            due_date=due,
            now=before_due,
            is_staff=True,
        )
        is False
    )
    assert (
        should_mask_correctness(
            show_correctness=ShowCorrectness.PAST_DUE.value,
            due_date=due,
            now=before_due,
            is_staff=False,
        )
        is True
    )
    assert (
        should_mask_correctness(
            show_correctness=ShowCorrectness.PAST_DUE.value,
            due_date=due,
            now=after_due,
            is_staff=False,
        )
        is False
    )
    assert (
        should_mask_correctness(
            show_correctness=ShowCorrectness.PAST_DUE.value,
            due_date=None,
            now=after_due,
            is_staff=False,
        )
        is True
    )


def test_mask_verdict_payload_hides_and_reveals_cleanly() -> None:
    details: dict[str, object] = {"subtask_results": [{"subtask_id": 1, "score": 100.0}]}

    masked = mask_verdict_payload(
        verdict="AC",
        raw_score=100.0,
        details_json=details,
        should_mask=True,
    )
    assert masked.verdict == "HIDDEN"
    assert masked.raw_score is None
    assert masked.details_json is None
    assert masked.is_masked is True

    revealed = mask_verdict_payload(
        verdict="AC",
        raw_score=100.0,
        details_json=details,
        should_mask=False,
    )
    assert revealed.verdict == "AC"
    assert revealed.raw_score == 100.0
    assert revealed.details_json == details
    assert revealed.is_masked is False
