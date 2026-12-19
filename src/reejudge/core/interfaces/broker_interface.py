from __future__ import annotations

from typing import Any, Protocol

from reejudge.core.constants import (
    DEFAULT_PENDING_SLOT_TTL_SECONDS,
    DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
)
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


class ResultsStreamConsumerPort(Protocol):
    def ensure_results_group(self) -> None: ...

    def read_results_batch(
        self,
        consumer_id: str,
        *,
        count: int = 10,
        block_ms: int = 2_000,
    ) -> list[tuple[str, dict[str, Any]]]: ...

    def ack_result(self, msg_id: str) -> None: ...

    def autoclaim_stale_results(
        self,
        consumer_id: str,
        *,
        min_idle_ms: int = DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
        count: int = 10,
    ) -> list[tuple[str, dict[str, Any]]]: ...
