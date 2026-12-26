from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from reejudge.core.enums import ScoreboardVisibility
from reejudge.core.helpers.time_helper import to_utc
from reejudge.modules.contests.dtos.contest_dto import (
    ContestProblemEntryInputDTO,
    ContestProblemItemDTO,
)


def generate_problem_alias(index: int) -> str:
    """Convert 0-based index into spreadsheet-style contest alias (A..Z, AA..)."""
    if index < 0:
        raise ValueError("index must be >= 0")
    chars: list[str] = []
    n = index
    while True:
        chars.append(chr(ord("A") + (n % 26)))
        n = (n // 26) - 1
        if n < 0:
            break
    return "".join(reversed(chars))


def build_synced_problem_entries(
    problem_ids: Sequence[int],
    existing_problems: Sequence[ContestProblemItemDTO] = (),
) -> tuple[ContestProblemEntryInputDTO, ...]:
    """Preserve existing aliases for retained problems and assign A..Z for new ones."""
    existing_alias_by_id = {item.problem_id: item.alias for item in existing_problems}
    deduped_ids = list(dict.fromkeys(int(pid) for pid in problem_ids))
    used_aliases = {
        existing_alias_by_id[pid] for pid in deduped_ids if pid in existing_alias_by_id
    }

    entries: list[ContestProblemEntryInputDTO] = []
    next_alias_idx = 0
    for sort_order, pid in enumerate(deduped_ids):
        alias = existing_alias_by_id.get(pid)
        if not alias:
            while True:
                candidate = generate_problem_alias(next_alias_idx)
                next_alias_idx += 1
                if candidate not in used_aliases:
                    alias = candidate
                    used_aliases.add(candidate)
                    break
        entries.append(
            ContestProblemEntryInputDTO(
                problem_id=pid,
                alias=alias,
                sort_order=sort_order,
            )
        )
    return tuple(entries)


def detect_exam_signals(
    *,
    format_name: str,
    is_time_limited: bool,
    is_proctored_exam: bool,
    is_practice_exam: bool,
    hide_after_due: bool,
) -> tuple[bool, tuple[str, ...]]:
    """Detect whether an Open edX subsection looks like an exam container."""
    signals: list[str] = []
    if is_time_limited:
        signals.append("TIMED_EXAM")
    if is_proctored_exam:
        signals.append("PROCTORED_EXAM")
    if is_practice_exam:
        signals.append("PRACTICE_EXAM")
    if format_name and "exam" in format_name.lower():
        signals.append("FORMAT_EXAM")
    if hide_after_due:
        signals.append("HIDE_AFTER_DUE")

    exam_triggers = {"TIMED_EXAM", "PROCTORED_EXAM", "PRACTICE_EXAM", "FORMAT_EXAM"}
    is_exam_like = any(sig in exam_triggers for sig in signals)
    return is_exam_like, tuple(signals)


def is_scoreboard_hidden_for_learner(
    *,
    visibility: str,
    end_time: datetime,
    unfrozen_at: datetime | None,
    now: datetime,
) -> bool:
    if visibility == ScoreboardVisibility.STAFF_ONLY.value:
        return True
    if visibility == ScoreboardVisibility.AFTER_END.value:
        return unfrozen_at is None and to_utc(now) < to_utc(end_time)
    return False
