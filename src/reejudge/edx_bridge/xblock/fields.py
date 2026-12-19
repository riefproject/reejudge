from __future__ import annotations

from typing import Any

from xblock.scorable import Score

try:
    from xblock.fields import ScoreField as _BaseScoreField
except ImportError:  # XBlock 5.2.x (Open edX release/ulmo.2) does not expose ScoreField
    from xblock.fields import JSONField as _BaseScoreField


class SafeScoreField(_BaseScoreField):
    """Score field with explicit JSON serialization across XBlock 5.2+ and 6.x."""

    MUTABLE = False

    def from_json(self, value: Score | dict[str, Any] | None) -> Score | None:
        if value is None or isinstance(value, Score):
            return value
        if not isinstance(value, dict) or set(value) != {"raw_earned", "raw_possible"}:
            raise TypeError("Scores must contain only 'raw_earned' and 'raw_possible' values.")

        raw_earned = float(value["raw_earned"])
        raw_possible = float(value["raw_possible"])
        if raw_possible < 0:
            raise ValueError(f"Expected non-negative raw_possible, got {raw_possible}.")
        if not 0.0 <= raw_earned <= raw_possible:
            raise ValueError(f"Expected raw_earned between 0 and {raw_possible}, got {raw_earned}.")
        return Score(raw_earned=raw_earned, raw_possible=raw_possible)

    enforce_type = from_json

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
