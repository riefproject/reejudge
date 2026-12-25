from __future__ import annotations

MAX_SLUG_LENGTH = 128


def normalize_slug(
    raw_slug: str,
    *,
    fallback: str = "problem",
    max_length: int = MAX_SLUG_LENGTH,
) -> str:
    cleaned = raw_slug.strip().lower()
    if not cleaned:
        return fallback[:max_length]
    return cleaned[:max_length]


def build_unique_slug_candidate(
    base_slug: str,
    existing_slugs: set[str],
    *,
    fallback: str = "problem",
    max_length: int = MAX_SLUG_LENGTH,
) -> str:
    normalized_existing = {item.strip().lower() for item in existing_slugs}
    base = normalize_slug(base_slug, fallback=fallback, max_length=max_length)
    if base not in normalized_existing:
        return base

    counter = 1
    while True:
        suffix = f"-{counter}"
        prefix_len = max(1, max_length - len(suffix))
        candidate = f"{base[:prefix_len]}{suffix}"
        if candidate not in normalized_existing:
            return candidate
        counter += 1
