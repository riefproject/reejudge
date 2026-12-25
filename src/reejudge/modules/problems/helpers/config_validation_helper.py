from __future__ import annotations

import math

from reejudge.core.constants import DEFAULT_MAX_SOURCE_BYTES
from reejudge.core.enums import (
    CheckerType,
    GradingPolicy,
    LanguageCode,
    ProblemGradingType,
    ProblemMode,
    ScoringStyle,
    ShowCorrectness,
    StatementFormat,
)
from reejudge.core.errors.exceptions import InvalidLanguageError, InvalidPayloadError
from reejudge.core.types import is_set
from reejudge.modules.problems.dtos.problem_config_dto import (
    ProblemConfigDTO,
    ProblemSummaryDTO,
    UpdateProblemConfigDTO,
)
from reejudge.modules.problems.helpers.starter_code_helper import (
    filter_starter_code_for_languages,
    validate_and_normalize_starter_code,
)

MIN_TIME_LIMIT_MS = 100
MAX_TIME_LIMIT_MS = 10_000
MIN_MEMORY_LIMIT_KB = 16_384
MAX_MEMORY_LIMIT_KB = 524_288
MIN_COMPLETION_THRESHOLD = 0.0
MAX_COMPLETION_THRESHOLD = 1.0

_VALID_LANGUAGES = frozenset(lang.value for lang in LanguageCode)
_ENUM_FIELDS: dict[str, frozenset[str]] = {
    "mode": frozenset(item.value for item in ProblemMode),
    "grading_type": frozenset(item.value for item in ProblemGradingType),
    "scoring_style": frozenset(item.value for item in ScoringStyle),
    "grading_policy": frozenset(item.value for item in GradingPolicy),
    "checker_type": frozenset(item.value for item in CheckerType),
    "show_correctness": frozenset(item.value for item in ShowCorrectness),
    "statement_format": frozenset(item.value for item in StatementFormat),
}


def to_problem_summary(config: ProblemConfigDTO) -> ProblemSummaryDTO:
    return ProblemSummaryDTO(
        problem_id=config.id,
        usage_key=config.usage_key,
        course_id=config.course_id,
        slug=config.slug,
        has_active_bundle=config.active_bundle_id is not None,
        mode=config.mode,
        grading_type=config.grading_type,
        scoring_style=config.scoring_style,
        allowed_languages=config.allowed_languages,
        allow_custom_run=config.allow_custom_run,
        max_score=config.max_score,
        due_date=config.due_date,
        is_setup_completed=config.is_setup_completed,
        starter_code=filter_starter_code_for_languages(
            config.starter_code,
            config.allowed_languages,
        ),
        title=config.title or config.slug,
        chapter=config.chapter,
        bank_problem_id=config.bank_problem_id,
        is_grading_overridden=config.is_grading_overridden,
        time_limit_ms=config.time_limit_ms,
        memory_limit_kb=config.memory_limit_kb,
        statement_format=config.statement_format,
        statement_html=config.statement_html,
    )


def _validate_languages(languages: tuple[str, ...]) -> None:
    if not languages:
        raise InvalidPayloadError(
            "allowed_languages must contain at least one supported language.",
            details={"field": "allowed_languages"},
        )
    invalid = sorted({lang for lang in languages if lang not in _VALID_LANGUAGES})
    if invalid:
        raise InvalidLanguageError(
            "One or more programming languages are not supported.",
            details={"field": "allowed_languages", "invalid_languages": invalid},
        )


def _is_positive_finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > 0.0


def validate_grading_spec_values(
    *,
    grading_type: str | None = None,
    scoring_style: str | None = None,
    checker_type: str | None = None,
    effective_checker_type: str,
    float_epsilon: float | None = None,
    has_float_epsilon: bool = False,
    effective_float_epsilon: float | None = None,
    time_limit_ms: int | None = None,
    memory_limit_kb: int | None = None,
    allowed_languages: tuple[str, ...] | None = None,
    starter_code: dict[str, str] | None = None,
    max_source_bytes: int = DEFAULT_MAX_SOURCE_BYTES,
) -> None:
    for field_name, val in (
        ("grading_type", grading_type),
        ("scoring_style", scoring_style),
        ("checker_type", checker_type),
    ):
        if val is not None and val not in _ENUM_FIELDS[field_name]:
            raise InvalidPayloadError(
                f"Invalid value for {field_name}.",
                details={"field": field_name, "allowed": sorted(_ENUM_FIELDS[field_name])},
            )

    if time_limit_ms is not None and not (MIN_TIME_LIMIT_MS <= time_limit_ms <= MAX_TIME_LIMIT_MS):
        raise InvalidPayloadError(
            f"time_limit_ms must be between {MIN_TIME_LIMIT_MS} and {MAX_TIME_LIMIT_MS}.",
            details={"field": "time_limit_ms"},
        )

    if memory_limit_kb is not None and not (
        MIN_MEMORY_LIMIT_KB <= memory_limit_kb <= MAX_MEMORY_LIMIT_KB
    ):
        raise InvalidPayloadError(
            f"memory_limit_kb must be between {MIN_MEMORY_LIMIT_KB} and {MAX_MEMORY_LIMIT_KB}.",
            details={"field": "memory_limit_kb"},
        )

    if allowed_languages is not None:
        _validate_languages(allowed_languages)

    if starter_code is not None:
        validate_and_normalize_starter_code(
            starter_code,
            max_source_bytes=max_source_bytes,
        )

    if has_float_epsilon and float_epsilon is not None and not _is_positive_finite(float_epsilon):
        raise InvalidPayloadError(
            "float_epsilon must be greater than 0.",
            details={"field": "float_epsilon"},
        )

    if effective_checker_type == CheckerType.FLOAT_EPSILON.value and not _is_positive_finite(
        effective_float_epsilon
    ):
        raise InvalidPayloadError(
            "float_epsilon greater than 0 is required when checker_type is FLOAT_EPSILON.",
            details={"field": "float_epsilon"},
        )


def validate_problem_config_update(
    current: ProblemConfigDTO,
    update: UpdateProblemConfigDTO,
    *,
    max_source_bytes: int = DEFAULT_MAX_SOURCE_BYTES,
) -> None:
    if is_set(update.slug) and not update.slug.strip():
        raise InvalidPayloadError("slug must not be empty.", details={"field": "slug"})

    for field_name in ("mode", "grading_policy", "show_correctness", "statement_format"):
        val = getattr(update, field_name)
        if is_set(val) and val not in _ENUM_FIELDS[field_name]:
            raise InvalidPayloadError(
                f"Invalid value for {field_name}.",
                details={"field": field_name, "allowed": sorted(_ENUM_FIELDS[field_name])},
            )

    effective_checker = update.checker_type if is_set(update.checker_type) else current.checker_type
    effective_epsilon = (
        update.float_epsilon if is_set(update.float_epsilon) else current.float_epsilon
    )
    validate_grading_spec_values(
        grading_type=update.grading_type if is_set(update.grading_type) else None,
        scoring_style=update.scoring_style if is_set(update.scoring_style) else None,
        checker_type=update.checker_type if is_set(update.checker_type) else None,
        effective_checker_type=effective_checker,
        float_epsilon=update.float_epsilon if is_set(update.float_epsilon) else None,
        has_float_epsilon=is_set(update.float_epsilon),
        effective_float_epsilon=effective_epsilon,
        time_limit_ms=update.time_limit_ms if is_set(update.time_limit_ms) else None,
        memory_limit_kb=update.memory_limit_kb if is_set(update.memory_limit_kb) else None,
        allowed_languages=update.allowed_languages if is_set(update.allowed_languages) else None,
        starter_code=update.starter_code if is_set(update.starter_code) else None,
        max_source_bytes=max_source_bytes,
    )

    if is_set(update.max_score) and not _is_positive_finite(update.max_score):
        raise InvalidPayloadError(
            "max_score must be greater than 0.", details={"field": "max_score"}
        )

    if is_set(update.completion_threshold) and (
        not math.isfinite(update.completion_threshold)
        or not (MIN_COMPLETION_THRESHOLD <= update.completion_threshold <= MAX_COMPLETION_THRESHOLD)
    ):
        raise InvalidPayloadError(
            "completion_threshold must be between 0.0 and 1.0.",
            details={"field": "completion_threshold"},
        )

    if is_set(update.max_attempts) and update.max_attempts is not None and update.max_attempts < 1:
        raise InvalidPayloadError(
            "max_attempts must be at least 1 or null.",
            details={"field": "max_attempts"},
        )
