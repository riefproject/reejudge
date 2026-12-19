from __future__ import annotations

import math

from reejudge.core.enums import (
    CheckerType,
    GradingPolicy,
    LanguageCode,
    ProblemMode,
    ScoringStyle,
    ShowCorrectness,
)
from reejudge.core.errors.exceptions import InvalidLanguageError, InvalidPayloadError
from reejudge.modules.problems.dtos.problem_config_dto import (
    ProblemConfigDTO,
    ProblemSummaryDTO,
    UpdateProblemConfigDTO,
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
    "scoring_style": frozenset(item.value for item in ScoringStyle),
    "grading_policy": frozenset(item.value for item in GradingPolicy),
    "checker_type": frozenset(item.value for item in CheckerType),
    "show_correctness": frozenset(item.value for item in ShowCorrectness),
}


def to_problem_summary(config: ProblemConfigDTO) -> ProblemSummaryDTO:
    return ProblemSummaryDTO(
        problem_id=config.id,
        usage_key=config.usage_key,
        course_id=config.course_id,
        slug=config.slug,
        has_active_bundle=config.active_bundle_id is not None,
        mode=config.mode,
        scoring_style=config.scoring_style,
        allowed_languages=config.allowed_languages,
        allow_custom_run=config.allow_custom_run,
        max_score=config.max_score,
        due_date=config.due_date,
    )


def _validate_languages(languages: tuple[str, ...] | None) -> None:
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


def validate_problem_config_update(
    current: ProblemConfigDTO,
    update: UpdateProblemConfigDTO,
) -> None:
    provided = update.provided_fields

    if "slug" in provided and (not update.slug or not update.slug.strip()):
        raise InvalidPayloadError("slug must not be empty.", details={"field": "slug"})

    for field_name, allowed_values in _ENUM_FIELDS.items():
        if field_name in provided:
            val = getattr(update, field_name)
            if val not in allowed_values:
                raise InvalidPayloadError(
                    f"Invalid value for {field_name}.",
                    details={"field": field_name, "allowed": sorted(allowed_values)},
                )

    if "time_limit_ms" in provided:
        tl = update.time_limit_ms
        if tl is None or not (MIN_TIME_LIMIT_MS <= tl <= MAX_TIME_LIMIT_MS):
            raise InvalidPayloadError(
                f"time_limit_ms must be between {MIN_TIME_LIMIT_MS} and {MAX_TIME_LIMIT_MS}.",
                details={"field": "time_limit_ms"},
            )

    if "memory_limit_kb" in provided:
        ml = update.memory_limit_kb
        if ml is None or not (MIN_MEMORY_LIMIT_KB <= ml <= MAX_MEMORY_LIMIT_KB):
            raise InvalidPayloadError(
                f"memory_limit_kb must be between {MIN_MEMORY_LIMIT_KB} and {MAX_MEMORY_LIMIT_KB}.",
                details={"field": "memory_limit_kb"},
            )

    if "allowed_languages" in provided:
        _validate_languages(update.allowed_languages)

    if "max_score" in provided and not _is_positive_finite(update.max_score):
        raise InvalidPayloadError(
            "max_score must be greater than 0.", details={"field": "max_score"}
        )

    if "completion_threshold" in provided:
        threshold = update.completion_threshold
        if (
            threshold is None
            or not math.isfinite(threshold)
            or not (MIN_COMPLETION_THRESHOLD <= threshold <= MAX_COMPLETION_THRESHOLD)
        ):
            raise InvalidPayloadError(
                "completion_threshold must be between 0.0 and 1.0.",
                details={"field": "completion_threshold"},
            )

    if "max_attempts" in provided and update.max_attempts is not None and update.max_attempts < 1:
        raise InvalidPayloadError(
            "max_attempts must be at least 1 or null.",
            details={"field": "max_attempts"},
        )

    if (
        "float_epsilon" in provided
        and update.float_epsilon is not None
        and not _is_positive_finite(update.float_epsilon)
    ):
        raise InvalidPayloadError(
            "float_epsilon must be greater than 0.",
            details={"field": "float_epsilon"},
        )

    effective_checker = update.checker_type if "checker_type" in provided else current.checker_type
    effective_epsilon = (
        update.float_epsilon if "float_epsilon" in provided else current.float_epsilon
    )
    if effective_checker == CheckerType.FLOAT_EPSILON.value and not _is_positive_finite(
        effective_epsilon
    ):
        raise InvalidPayloadError(
            "float_epsilon greater than 0 is required when checker_type is FLOAT_EPSILON.",
            details={"field": "float_epsilon"},
        )
