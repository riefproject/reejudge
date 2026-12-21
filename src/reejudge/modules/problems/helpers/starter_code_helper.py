from __future__ import annotations

from collections.abc import Mapping, Sequence

from reejudge.core.enums import LanguageCode
from reejudge.core.errors.exceptions import (
    InvalidLanguageError,
    InvalidPayloadError,
    PayloadTooLargeError,
)

_VALID_LANGUAGES = frozenset(lang.value for lang in LanguageCode)


def validate_and_normalize_starter_code(
    raw: object,
    *,
    max_source_bytes: int,
) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise InvalidPayloadError(
            "starter_code must be a JSON object mapping language codes to source code.",
            details={"field": "starter_code"},
        )

    invalid_languages: list[str] = []
    for key in raw:
        if not isinstance(key, str) or key not in _VALID_LANGUAGES:
            invalid_languages.append(str(key))

    if invalid_languages:
        raise InvalidLanguageError(
            "starter_code contains unsupported programming language(s).",
            details={
                "field": "starter_code",
                "invalid_languages": sorted(set(invalid_languages)),
            },
        )

    normalized: dict[str, str] = {}
    for lang, code in raw.items():
        if not isinstance(code, str):
            raise InvalidPayloadError(
                "starter_code values must be strings.",
                details={"field": "starter_code", "language": lang},
            )
        encoded_len = len(code.encode("utf-8"))
        if encoded_len > max_source_bytes:
            raise PayloadTooLargeError(
                "Starter code exceeds maximum allowed size.",
                details={
                    "field": "starter_code",
                    "language": lang,
                    "max_bytes": max_source_bytes,
                },
            )
        if code != "":
            normalized[lang] = code

    return normalized


def filter_starter_code_for_languages(
    starter_code: Mapping[str, str],
    allowed_languages: Sequence[str],
) -> dict[str, str]:
    return {lang: starter_code[lang] for lang in allowed_languages if starter_code.get(lang)}
