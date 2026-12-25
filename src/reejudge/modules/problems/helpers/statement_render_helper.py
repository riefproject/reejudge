from __future__ import annotations

import re
from pathlib import PurePosixPath

import markdown as md
import nh3

from reejudge.core.constants import DEFAULT_MAX_STATEMENT_ASSET_BYTES
from reejudge.core.enums import StatementFormat
from reejudge.core.errors.exceptions import InvalidPayloadError, PayloadTooLargeError

_ALLOWED_TAGS: set[str] = {
    "a",
    "abbr",
    "b",
    "blockquote",
    "br",
    "caption",
    "code",
    "col",
    "colgroup",
    "dd",
    "del",
    "details",
    "div",
    "dl",
    "dt",
    "em",
    "figcaption",
    "figure",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "i",
    "img",
    "ins",
    "kbd",
    "li",
    "mark",
    "ol",
    "p",
    "pre",
    "s",
    "samp",
    "small",
    "span",
    "strong",
    "sub",
    "summary",
    "sup",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "u",
    "ul",
    "var",
}

_ALLOWED_ATTRIBUTES: dict[str, set[str]] = {
    "*": {"class", "id", "title", "dir"},
    "a": {"href", "target"},
    "img": {"src", "alt", "width", "height", "loading"},
    "td": {"colspan", "rowspan", "align"},
    "th": {"colspan", "rowspan", "align", "scope"},
    "col": {"span"},
    "colgroup": {"span"},
    "ol": {"start", "type"},
    "code": {"data-language"},
    "pre": {"data-language"},
    "span": {"data-latex", "data-type", "data-math"},
    "div": {"data-latex", "data-type", "data-math"},
}

_ALLOWED_URL_SCHEMES: set[str] = {"http", "https", "mailto"}

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")

_ALLOWED_IMAGE_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def sanitize_statement_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    return nh3.clean(
        raw_html,
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRIBUTES,
        url_schemes=_ALLOWED_URL_SCHEMES,
        link_rel="noopener noreferrer",
        strip_comments=True,
    )


def render_statement(statement_format: str, statement_source: str) -> tuple[str, str]:
    normalized_fmt = statement_format.strip().upper()
    if normalized_fmt not in {item.value for item in StatementFormat}:
        raise InvalidPayloadError(
            f"Unsupported statement_format '{statement_format}'.",
            details={"field": "statement_format", "allowed": [m.value for m in StatementFormat]},
        )

    source = statement_source or ""
    if not source.strip():
        return "", ""

    if normalized_fmt == StatementFormat.MARKDOWN.value:
        rendered = md.markdown(
            source,
            extensions=["extra", "fenced_code", "tables", "sane_lists"],
        )
        return source, sanitize_statement_html(rendered)

    sanitized = sanitize_statement_html(source)
    return sanitized, sanitized


def _detect_image_mime_from_magic(raw_bytes: bytes) -> str | None:
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    if raw_bytes.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return None


def normalize_and_validate_statement_asset(
    filename: str,
    raw_bytes: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_STATEMENT_ASSET_BYTES,
) -> tuple[str, str]:
    if not raw_bytes:
        raise InvalidPayloadError(
            "Uploaded asset file is empty.",
            details={"field": "file"},
        )
    if len(raw_bytes) > max_bytes:
        raise PayloadTooLargeError(
            f"Uploaded image exceeds maximum size of {max_bytes} bytes.",
            details={"field": "file", "max_bytes": max_bytes, "size_bytes": len(raw_bytes)},
        )

    base_name = PurePosixPath(filename.replace("\\", "/")).name
    suffix = PurePosixPath(base_name).suffix.lower()
    expected_mime = _ALLOWED_IMAGE_EXTENSIONS.get(suffix)
    if expected_mime is None:
        raise InvalidPayloadError(
            "Only PNG, JPEG, WebP, and GIF images are allowed for statement assets.",
            details={
                "field": "file",
                "allowed_extensions": sorted(_ALLOWED_IMAGE_EXTENSIONS.keys()),
            },
        )

    detected_mime = _detect_image_mime_from_magic(raw_bytes)
    if detected_mime != expected_mime:
        raise InvalidPayloadError(
            "Uploaded file content does not match its image extension.",
            details={
                "field": "file",
                "expected_content_type": expected_mime,
                "detected_content_type": detected_mime,
            },
        )

    stem = PurePosixPath(base_name).stem
    safe_stem = _SAFE_FILENAME_RE.sub("_", stem).strip("._-") or "image"
    normalized_name = f"{safe_stem[:80]}{suffix}"
    return normalized_name, detected_mime


def rewrite_statement_asset_urls(
    text: str, old_bank_problem_id: int, new_bank_problem_id: int
) -> str:
    if not text or old_bank_problem_id == new_bank_problem_id:
        return text
    return text.replace(
        f"/bank-problems/{old_bank_problem_id}/assets/",
        f"/bank-problems/{new_bank_problem_id}/assets/",
    )
