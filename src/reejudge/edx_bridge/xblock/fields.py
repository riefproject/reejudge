from __future__ import annotations

from typing import Any

from xblock.fields import ScoreField
from xblock.scorable import Score


class SafeScoreField(ScoreField):
    """ScoreField subclass with explicit JSON serialization for XBlock 6.2.0 compatibility."""

    def to_json(self, value: Score | dict[str, Any] | None) -> dict[str, float] | None:
        if value is None:
            return None
        if isinstance(value, Score):
            return {
                "raw_earned": float(value.raw_earned),
                "raw_possible": float(value.raw_possible),
            }
        if isinstance(value, dict):
            return {
                "raw_earned": float(value["raw_earned"]),
                "raw_possible": float(value["raw_possible"]),
            }
        raise TypeError(f"SafeScoreField cannot serialize {type(value).__name__}")
