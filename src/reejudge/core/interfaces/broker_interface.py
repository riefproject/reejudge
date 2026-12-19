from __future__ import annotations

from typing import Any, Protocol

from reejudge.core.constants import DEFAULT_PENDING_SLOT_TTL_SECONDS
from reejudge.core.enums import JobPriority


class JobBrokerPort(Protocol):
    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = DEFAULT_PENDING_SLOT_TTL_SECONDS,
    ) -> bool: ...

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None: ...

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str: ...

    def get_running_status(self, job_id: str) -> str | None: ...

    def clear_running_status(self, job_id: str) -> None: ...

    def invalidate_scoreboard(self, contest_id: int) -> None: ...
