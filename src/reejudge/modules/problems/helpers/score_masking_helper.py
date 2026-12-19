from __future__ import annotations

from datetime import datetime

from reejudge.core.enums import ShowCorrectness
from reejudge.core.helpers.time_helper import to_utc
from reejudge.modules.problems.dtos.problem_config_dto import MaskedVerdictDTO


def should_mask_correctness(
    *,
    show_correctness: str,
    due_date: datetime | None,
    now: datetime,
    is_staff: bool,
) -> bool:
    if is_staff:
        return False
    if show_correctness == ShowCorrectness.ALWAYS.value:
        return False
    if show_correctness == ShowCorrectness.NEVER.value:
        return True
    if show_correctness == ShowCorrectness.PAST_DUE.value:
        if due_date is None:
            return True
        return to_utc(now) < to_utc(due_date)
    return True


def mask_verdict_payload(
    *,
    verdict: str | None,
    raw_score: float | None,
    details_json: dict[str, object] | None,
    should_mask: bool,
) -> MaskedVerdictDTO:
    if should_mask:
        return MaskedVerdictDTO(
            verdict="HIDDEN" if verdict is not None else None,
            raw_score=None,
            details_json=None,
            is_masked=True,
        )
    return MaskedVerdictDTO(
        verdict=verdict,
        raw_score=raw_score,
        details_json=details_json,
        is_masked=False,
    )
