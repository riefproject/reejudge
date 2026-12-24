from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from reejudge.core.enums import StatementLinkStatus


@dataclass(frozen=True, slots=True)
class LatestLanguageSubmissionDTO:
    language: str
    submission_id: int
    source_code: str
    submitted_at: datetime


@dataclass(frozen=True, slots=True)
class LanguageInitialCodeDTO:
    source_code: str
    origin: str
    submission_id: int | None
    submitted_at: datetime | None


@dataclass(frozen=True, slots=True)
class EditorStateDTO:
    problem_id: int
    allowed_languages: tuple[str, ...]
    default_language: str
    default_source_code: str
    default_source_origin: str
    last_submission_id: int | None
    last_submitted_at: datetime | None
    initial_code_by_language: dict[str, LanguageInitialCodeDTO]
    starter_code: dict[str, str]
    statement_usage_key: str | None = None
    statement_html: str | None = None
    statement_status: str = StatementLinkStatus.UNLINKED.value
