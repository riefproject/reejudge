from __future__ import annotations

from reejudge.modules.problems.helpers.slug_helper import (
    MAX_SLUG_LENGTH,
    build_unique_slug_candidate,
    normalize_slug,
)


def test_normalize_slug_trims_lowercases_and_falls_back() -> None:
    assert normalize_slug("  M1-Durasi-Video  ") == "m1-durasi-video"
    assert normalize_slug("   ") == "problem"
    assert normalize_slug("   ", fallback="") == ""
    assert len(normalize_slug("a" * 200)) == MAX_SLUG_LENGTH


def test_build_unique_slug_candidate_appends_numeric_suffix_case_insensitively() -> None:
    existing = {"problem", "Problem-1", "problem-2"}
    assert build_unique_slug_candidate("PROBLEM", existing) == "problem-3"
    assert build_unique_slug_candidate("fresh-slug", existing) == "fresh-slug"

    long_base = "x" * MAX_SLUG_LENGTH
    candidate = build_unique_slug_candidate(long_base, {long_base})
    assert len(candidate) == MAX_SLUG_LENGTH
    assert candidate.endswith("-1")
