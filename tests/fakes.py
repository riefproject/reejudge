from __future__ import annotations

from typing import Any

from django.db import connection

from reejudge.core.constants import (
    DEFAULT_PENDING_SLOT_TTL_SECONDS,
    DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
    DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS,
)
from reejudge.core.enums import JobPriority, ScoreboardView
from reejudge.core.errors.exceptions import BrokerUnavailableError
from reejudge.modules.grading.dtos import GradePublishPayloadDTO
from reejudge.modules.grading.interfaces import InMemoryGradePublisher


class InMemoryStreamsBroker:
    """Shared in-memory test double implementing JobBrokerPort & ResultsStreamConsumerPort."""

    def __init__(self) -> None:
        self.pending: dict[int, set[str]] = {}
        self.status_cache: dict[str, str] = {}
        self.jobs: list[tuple[JobPriority, str, dict[str, Any]]] = []
        self.released_slots: list[tuple[int, str]] = []
        self.cleared_status_keys: list[str] = []
        self.invalidated_contests: list[int] = []
        self.scoreboard_cache: dict[tuple[int, str], dict[str, Any]] = {}
        self.results: list[tuple[str, dict[str, Any]]] = []
        self.unacked_results: list[tuple[str, dict[str, Any]]] = []
        self.acked_ids: list[str] = []
        self.ensured_group: bool = False
        self.fail_enqueue_remaining: int = 0
        self._seq: int = 0

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = DEFAULT_PENDING_SLOT_TTL_SECONDS,
    ) -> bool:
        del now_sec, ttl_sec
        slots = self.pending.setdefault(user_id, set())
        if len(slots) >= max_pending:
            return False
        slots.add(job_id)
        return True

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        self.pending.setdefault(user_id, set()).discard(job_id)
        self.released_slots.append((user_id, job_id))

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        if self.fail_enqueue_remaining > 0:
            self.fail_enqueue_remaining -= 1
            raise BrokerUnavailableError("Simulated Redis failure")
        self._seq += 1
        msg_id = f"1766078400-{self._seq}"
        self.jobs.append((priority, msg_id, payload))
        return msg_id

    def get_running_status(self, job_id: str) -> str | None:
        return self.status_cache.get(job_id)

    def clear_running_status(self, job_id: str) -> None:
        self.status_cache.pop(job_id, None)
        self.cleared_status_keys.append(job_id)

    def get_scoreboard(self, contest_id: int, view: ScoreboardView) -> dict[str, Any] | None:
        return self.scoreboard_cache.get((contest_id, view.value))

    def set_scoreboard(
        self,
        contest_id: int,
        view: ScoreboardView,
        payload: dict[str, Any],
        *,
        ttl_sec: int = DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS,
    ) -> None:
        del ttl_sec
        self.scoreboard_cache[(contest_id, view.value)] = dict(payload)

    def invalidate_scoreboard(self, contest_id: int) -> None:
        self.invalidated_contests.append(contest_id)
        for view in (ScoreboardView.OFFICIAL.value, ScoreboardView.FROZEN.value):
            self.scoreboard_cache.pop((contest_id, view), None)

    def push_result(self, payload: dict[str, Any], *, msg_id: str | None = None) -> str:
        if msg_id is None:
            self._seq += 1
            msg_id = f"1766078500-{self._seq}"
        self.results.append((msg_id, payload))
        return msg_id

    def ensure_results_group(self) -> None:
        self.ensured_group = True

    def read_results_batch(
        self,
        consumer_id: str,
        *,
        count: int = 10,
        block_ms: int = 2_000,
    ) -> list[tuple[str, dict[str, Any]]]:
        del consumer_id, block_ms
        batch = self.results[:count]
        del self.results[:count]
        self.unacked_results.extend(batch)
        return batch

    def ack_result(self, msg_id: str) -> None:
        self.acked_ids.append(msg_id)
        self.unacked_results = [(mid, p) for mid, p in self.unacked_results if mid != msg_id]

    def autoclaim_stale_results(
        self,
        consumer_id: str,
        *,
        min_idle_ms: int = DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
        count: int = 10,
    ) -> list[tuple[str, dict[str, Any]]]:
        del consumer_id, min_idle_ms
        return list(self.unacked_results[:count])


class TransactionAssertingGradePublisher(InMemoryGradePublisher):
    """InMemoryGradePublisher recording whether each call ran inside a DB transaction."""

    def __init__(self) -> None:
        super().__init__()
        self.in_atomic_flags: list[bool] = []

    def publish_score(self, payload: GradePublishPayloadDTO) -> None:
        self.in_atomic_flags.append(bool(connection.in_atomic_block))
        super().publish_score(payload)

    def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None:
        self.in_atomic_flags.append(bool(connection.in_atomic_block))
        super().emit_completion(user_id, course_id, usage_key)
