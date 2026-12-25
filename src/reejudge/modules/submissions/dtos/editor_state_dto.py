from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from reejudge.core.enums import StatementFormat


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
    bank_problem_id: int = 0
    is_grading_overridden: bool = False
    time_limit_ms: int = 2000
    memory_limit_kb: int = 262144
    statement_format: str = StatementFormat.MARKDOWN.value
    statement_html: str = ""
