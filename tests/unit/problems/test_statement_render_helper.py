from __future__ import annotations

import pytest

from reejudge.core.errors.exceptions import InvalidPayloadError, PayloadTooLargeError
from reejudge.modules.problems.helpers.statement_render_helper import (
    normalize_and_validate_statement_asset,
    render_statement,
    rewrite_statement_asset_urls,
    sanitize_statement_html,
)

_MINIMAL_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
_MINIMAL_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
_MINIMAL_WEBP = b"RIFF\x10\x00\x00\x00WEBP" + b"\x00" * 8
_MINIMAL_GIF = b"GIF89a" + b"\x00" * 16


def test_render_statement_supports_dual_markdown_and_inline_html_with_sanitization() -> None:
    md_source = (
        "# Range Minimum Query\n\n"
        'Given **N** numbers with <span data-latex="1 \\le N \\le 10^5">math</span>.\n\n'
        "<table><tr><th>Input</th><th>Output</th></tr><tr><td>1 2</td><td>1</td></tr></table>\n"
        "<script>alert('xss')</script>"
        '<img src="/api/reejudge/v1/bank-problems/1/assets/fig.png" onerror="alert(1)" alt="fig"/>'
        '<a href="javascript:alert(2)">bad</a>'
    )
    norm_src, html = render_statement("MARKDOWN", md_source)
    assert norm_src == md_source
    assert "<h1>Range Minimum Query</h1>" in html
    assert "<strong>N</strong>" in html
    assert 'data-latex="1 \\le N \\le 10^5"' in html
    assert "<table>" in html
    assert "<script>" not in html
    assert "onerror" not in html
    assert "javascript:" not in html
    assert 'src="/api/reejudge/v1/bank-problems/1/assets/fig.png"' in html


def test_render_statement_html_mode_sanitizes_both_source_and_output() -> None:
    raw = '<p>Hello <b>World</b></p><iframe src="https://evil.test"></iframe>'
    norm_src, html = render_statement("HTML", raw)
    assert norm_src == html
    assert "<p>Hello <b>World</b></p>" in html
    assert "<iframe" not in html
    assert sanitize_statement_html("") == ""


def test_validate_statement_asset_magic_bytes_and_limits() -> None:
    assert normalize_and_validate_statement_asset("my diagram (1).PNG", _MINIMAL_PNG) == (
        "my_diagram_1.png",
        "image/png",
    )
    assert normalize_and_validate_statement_asset("pic.jpg", _MINIMAL_JPEG) == (
        "pic.jpg",
        "image/jpeg",
    )
    assert normalize_and_validate_statement_asset("pic.webp", _MINIMAL_WEBP) == (
        "pic.webp",
        "image/webp",
    )
    assert normalize_and_validate_statement_asset("anim.gif", _MINIMAL_GIF) == (
        "anim.gif",
        "image/gif",
    )

    with pytest.raises(InvalidPayloadError):
        normalize_and_validate_statement_asset("evil.svg", b"<svg onload='alert(1)'/>")

    with pytest.raises(InvalidPayloadError):
        normalize_and_validate_statement_asset("fake.png", b"not-a-png-header")

    with pytest.raises(PayloadTooLargeError):
        normalize_and_validate_statement_asset("huge.png", _MINIMAL_PNG, max_bytes=10)


def test_rewrite_statement_asset_urls_updates_only_matching_bank_id() -> None:
    text = (
        "![fig](/api/reejudge/v1/bank-problems/7/assets/tree.png) "
        "and /api/reejudge/v1/bank-problems/9/assets/other.png"
    )
    rewritten = rewrite_statement_asset_urls(text, 7, 42)
    assert "/api/reejudge/v1/bank-problems/42/assets/tree.png" in rewritten
    assert "/api/reejudge/v1/bank-problems/9/assets/other.png" in rewritten
