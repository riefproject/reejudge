from __future__ import annotations

from datetime import datetime
from typing import Protocol


class ContestContextResolverPort(Protocol):
    def get_active_contest_end_time(self, problem_id: int) -> datetime | None: ...

    def get_effective_allowed_languages(
        self,
        problem_id: int,
        *,
        user_id: int | None = None,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> tuple[str, ...] | None: ...
