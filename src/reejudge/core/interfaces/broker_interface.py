from __future__ import annotations

from typing import Any, Protocol

from reejudge.core.constants import (
    DEFAULT_PENDING_SLOT_TTL_SECONDS,
    DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
    DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS,
)
from reejudge.core.enums import JobPriority, ScoreboardView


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


class ScoreboardCachePort(Protocol):
    def get_scoreboard(self, contest_id: int, view: ScoreboardView) -> dict[str, Any] | None: ...

    def set_scoreboard(
        self,
        contest_id: int,
        view: ScoreboardView,
        payload: dict[str, Any],
        *,
        ttl_sec: int = DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS,
    ) -> None: ...

    def invalidate_scoreboard(self, contest_id: int) -> None: ...
