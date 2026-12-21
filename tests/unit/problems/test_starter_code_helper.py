from __future__ import annotations

import pytest

from reejudge.core.errors.exceptions import (
    InvalidLanguageError,
    InvalidPayloadError,
    PayloadTooLargeError,
)
from reejudge.modules.problems.helpers.starter_code_helper import (
    filter_starter_code_for_languages,
    validate_and_normalize_starter_code,
)


def test_validate_and_normalize_starter_code_accepts_valid_map_and_strips_blank() -> None:
    normalized = validate_and_normalize_starter_code(
        {
            "C": "int main(void) { return 0; }\n",
            "CPP20": "",
            "PY312": "print(input())\n",
            "JAVA21": "public class Main {}\n",
            "NODE22": "console.log(1);\n",
            "GO124": "package main\n",
            "RUST": "fn main() {}\n",
        },
        max_source_bytes=1024,
    )
    assert normalized == {
        "C": "int main(void) { return 0; }\n",
        "PY312": "print(input())\n",
        "JAVA21": "public class Main {}\n",
        "NODE22": "console.log(1);\n",
        "GO124": "package main\n",
        "RUST": "fn main() {}\n",
    }


def test_validate_and_normalize_starter_code_rejects_non_dict_and_non_string() -> None:
    with pytest.raises(InvalidPayloadError):
        validate_and_normalize_starter_code(["CPP20"], max_source_bytes=1024)

    with pytest.raises(InvalidPayloadError):
        validate_and_normalize_starter_code({"CPP20": 123}, max_source_bytes=1024)


def test_validate_and_normalize_starter_code_rejects_unsupported_language() -> None:
    with pytest.raises(InvalidLanguageError) as exc_info:
        validate_and_normalize_starter_code({"JAVA": "class Main {}"}, max_source_bytes=1024)

    assert exc_info.value.details["invalid_languages"] == ["JAVA"]


def test_validate_and_normalize_starter_code_enforces_utf8_byte_limit() -> None:
    oversized = "é" * 20  # 40 UTF-8 bytes
    with pytest.raises(PayloadTooLargeError) as exc_info:
        validate_and_normalize_starter_code({"PY312": oversized}, max_source_bytes=30)

    assert exc_info.value.details["language"] == "PY312"
    assert exc_info.value.details["max_bytes"] == 30


def test_filter_starter_code_for_languages_preserves_order_and_drops_disallowed() -> None:
    filtered = filter_starter_code_for_languages(
        {
            "C": "/* c */",
            "CPP20": "// cpp",
            "PY312": "",
        },
        ["PY312", "CPP20"],
    )
    assert list(filtered.items()) == [("CPP20", "// cpp")]
