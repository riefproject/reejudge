from __future__ import annotations

from reejudge.core.interfaces.contest_context_interface import ContestContextResolverPort

_contest_context_resolver: ContestContextResolverPort | None = None


def register_contest_context_resolver(
    resolver: ContestContextResolverPort | None,
) -> None:
    global _contest_context_resolver
    _contest_context_resolver = resolver


def get_contest_context_resolver() -> ContestContextResolverPort | None:
    return _contest_context_resolver
