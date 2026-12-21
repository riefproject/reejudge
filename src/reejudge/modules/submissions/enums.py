from __future__ import annotations

from enum import StrEnum


class EditorSourceOrigin(StrEnum):
    LAST_SUBMISSION = "LAST_SUBMISSION"
    STARTER_CODE = "STARTER_CODE"
    EMPTY = "EMPTY"
