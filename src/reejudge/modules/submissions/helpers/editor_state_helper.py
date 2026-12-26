from __future__ import annotations

from collections.abc import Mapping, Sequence

from reejudge.core.enums import LanguageCode, ProblemGradingType, StatementFormat
from reejudge.modules.problems.helpers.starter_code_helper import filter_starter_code_for_languages
from reejudge.modules.submissions.dtos.editor_state_dto import (
    EditorStateDTO,
    LanguageInitialCodeDTO,
    LatestLanguageSubmissionDTO,
)
from reejudge.modules.submissions.enums import EditorSourceOrigin


def resolve_editor_state(
    *,
    problem_id: int,
    allowed_languages: Sequence[str],
    starter_code: Mapping[str, str],
    latest_submissions: Mapping[str, LatestLanguageSubmissionDTO],
    bank_problem_id: int = 0,
    time_limit_ms: int = 2000,
    memory_limit_kb: int = 262144,
    statement_format: str = StatementFormat.MARKDOWN.value,
    statement_html: str = "",
    grading_type: str = ProblemGradingType.BATCH.value,
    has_active_bundle: bool = False,
    allow_custom_run: bool = True,
) -> EditorStateDTO:
    allowed_tuple = tuple(allowed_languages)
    filtered_starter = filter_starter_code_for_languages(starter_code, allowed_tuple)

    initial_by_language: dict[str, LanguageInitialCodeDTO] = {}
    for lang in allowed_tuple:
        latest = latest_submissions.get(lang)
        if latest is not None:
            initial_by_language[lang] = LanguageInitialCodeDTO(
                source_code=latest.source_code,
                origin=EditorSourceOrigin.LAST_SUBMISSION.value,
                submission_id=latest.submission_id,
                submitted_at=latest.submitted_at,
            )
        elif starter_text := filtered_starter.get(lang):
            initial_by_language[lang] = LanguageInitialCodeDTO(
                source_code=starter_text,
                origin=EditorSourceOrigin.STARTER_CODE.value,
                submission_id=None,
                submitted_at=None,
            )
        else:
            initial_by_language[lang] = LanguageInitialCodeDTO(
                source_code="",
                origin=EditorSourceOrigin.EMPTY.value,
                submission_id=None,
                submitted_at=None,
            )

    allowed_latest = [
        latest_submissions[lang] for lang in allowed_tuple if lang in latest_submissions
    ]
    if allowed_latest:
        newest = max(allowed_latest, key=lambda item: (item.submitted_at, item.submission_id))
        default_language = newest.language
        default_source_code = newest.source_code
        default_source_origin = EditorSourceOrigin.LAST_SUBMISSION.value
        last_submission_id: int | None = newest.submission_id
        last_submitted_at = newest.submitted_at
    else:
        starter_lang = next((lang for lang in allowed_tuple if filtered_starter.get(lang)), None)
        if starter_lang is not None:
            default_language = starter_lang
            default_source_code = filtered_starter[starter_lang]
            default_source_origin = EditorSourceOrigin.STARTER_CODE.value
        else:
            default_language = allowed_tuple[0] if allowed_tuple else LanguageCode.CPP20.value
            default_source_code = ""
            default_source_origin = EditorSourceOrigin.EMPTY.value
        last_submission_id = None
        last_submitted_at = None

    return EditorStateDTO(
        problem_id=problem_id,
        allowed_languages=allowed_tuple,
        default_language=default_language,
        default_source_code=default_source_code,
        default_source_origin=default_source_origin,
        last_submission_id=last_submission_id,
        last_submitted_at=last_submitted_at,
        initial_code_by_language=initial_by_language,
        starter_code=filtered_starter,
        bank_problem_id=bank_problem_id,
        time_limit_ms=time_limit_ms,
        memory_limit_kb=memory_limit_kb,
        statement_format=statement_format,
        statement_html=statement_html,
        grading_type=grading_type,
        has_active_bundle=has_active_bundle,
        allow_custom_run=allow_custom_run,
    )
