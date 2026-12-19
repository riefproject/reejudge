from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

import redis
from django.conf import settings
from redis.exceptions import NoScriptError, RedisError, ResponseError

from reejudge.core.constants import (
    DEFAULT_BROKER_TIMEOUT_SECONDS,
    DEFAULT_PENDING_SLOT_TTL_SECONDS,
    DEFAULT_REDIS_URL,
    DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
    DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS,
    REDIS_CONSUMER_GROUP_LMS,
    REDIS_KEY_PENDING_PREFIX,
    REDIS_KEY_SCOREBOARD_PREFIX,
    REDIS_KEY_STATUS_CACHE_PREFIX,
    REDIS_STREAM_JOBS_HIGH,
    REDIS_STREAM_JOBS_LOW,
    REDIS_STREAM_JOBS_NORMAL,
    REDIS_STREAM_MAXLEN,
    REDIS_STREAM_PAYLOAD_FIELD,
    REDIS_STREAM_RESULTS,
)
from reejudge.core.enums import JobPriority, ScoreboardView
from reejudge.core.errors.exceptions import BrokerUnavailableError

_PRIORITY_STREAM_MAP: dict[JobPriority, str] = {
    JobPriority.HIGH: REDIS_STREAM_JOBS_HIGH,
    JobPriority.NORMAL: REDIS_STREAM_JOBS_NORMAL,
    JobPriority.LOW: REDIS_STREAM_JOBS_LOW,
}

_PENDING_KEY_EXTRA_TTL_SECONDS = 60

_RESERVE_PENDING_SLOT_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local cutoff = "(" .. ARGV[2]
local max_pending = tonumber(ARGV[3])
local job_id = ARGV[4]
local key_ttl = tonumber(ARGV[5])

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
if redis.call('ZCARD', key) >= max_pending then
    return 0
end
redis.call('ZADD', key, now, job_id)
redis.call('EXPIRE', key, key_ttl)
return 1
""".strip()


class RedisStreamsBrokerClient:
    def __init__(
        self,
        *,
        redis_client: redis.Redis[str] | None = None,
        redis_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        if redis_client is not None:
            self._client: redis.Redis[str] = redis_client
        else:
            url = redis_url or str(getattr(settings, "REEJUDGE_REDIS_URL", DEFAULT_REDIS_URL))
            timeout = (
                timeout_seconds
                if timeout_seconds is not None
                else float(
                    getattr(
                        settings,
                        "REEJUDGE_BROKER_TIMEOUT_SECONDS",
                        DEFAULT_BROKER_TIMEOUT_SECONDS,
                    )
                )
            )
            self._client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_timeout=timeout,
                socket_connect_timeout=timeout,
            )
        self._reserve_script_sha: str | None = None

    @staticmethod
    def stream_for_priority(priority: JobPriority) -> str:
        return _PRIORITY_STREAM_MAP[priority]

    @staticmethod
    def pending_key(user_id: int) -> str:
        return f"{REDIS_KEY_PENDING_PREFIX}{user_id}"

    @staticmethod
    def status_cache_key(job_id: str) -> str:
        return f"{REDIS_KEY_STATUS_CACHE_PREFIX}{job_id}"

    def _eval_reserve_script(self, key: str, args: tuple[object, ...]) -> int:
        if self._reserve_script_sha is None:
            self._reserve_script_sha = str(self._client.script_load(_RESERVE_PENDING_SLOT_LUA))
        try:
            return int(self._client.evalsha(self._reserve_script_sha, 1, key, *args))
        except NoScriptError:
            self._reserve_script_sha = str(self._client.script_load(_RESERVE_PENDING_SLOT_LUA))
            return int(self._client.evalsha(self._reserve_script_sha, 1, key, *args))

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = DEFAULT_PENDING_SLOT_TTL_SECONDS,
    ) -> bool:
        key = self.pending_key(user_id)
        cutoff = now_sec - ttl_sec
        key_ttl = ttl_sec + _PENDING_KEY_EXTRA_TTL_SECONDS
        try:
            reserved = self._eval_reserve_script(
                key,
                (now_sec, cutoff, max_pending, job_id, key_ttl),
            )
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to reserve pending grading slot.") from exc
        return reserved == 1

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        try:
            self._client.zrem(self.pending_key(user_id), job_id)
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to release pending grading slot.") from exc

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        stream = self.stream_for_priority(priority)
        serialized = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        try:
            msg_id = self._client.xadd(
                stream,
                {REDIS_STREAM_PAYLOAD_FIELD: serialized},
                maxlen=REDIS_STREAM_MAXLEN,
                approximate=True,
            )
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to enqueue grading job.") from exc
        return str(msg_id)

    def get_running_status(self, job_id: str) -> str | None:
        try:
            value = self._client.get(self.status_cache_key(job_id))
        except RedisError:
            return None
        return str(value) if value is not None else None

    def clear_running_status(self, job_id: str) -> None:
        try:
            self._client.delete(self.status_cache_key(job_id))
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to clear running status cache.") from exc

    def get_scoreboard(self, contest_id: int, view: ScoreboardView) -> dict[str, Any] | None:
        key = f"{REDIS_KEY_SCOREBOARD_PREFIX}{contest_id}:{view.value}"
        try:
            raw = self._client.get(key)
        except RedisError:
            return None
        if raw is None:
            return None
        decoded = json.loads(str(raw))
        return decoded if isinstance(decoded, dict) else None

    def set_scoreboard(
        self,
        contest_id: int,
        view: ScoreboardView,
        payload: dict[str, Any],
        *,
        ttl_sec: int = DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS,
    ) -> None:
        key = f"{REDIS_KEY_SCOREBOARD_PREFIX}{contest_id}:{view.value}"
        serialized = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        try:
            self._client.set(key, serialized, ex=ttl_sec)
        except RedisError:
            return

    def invalidate_scoreboard(self, contest_id: int) -> None:
        official_key = f"{REDIS_KEY_SCOREBOARD_PREFIX}{contest_id}:{ScoreboardView.OFFICIAL.value}"
        frozen_key = f"{REDIS_KEY_SCOREBOARD_PREFIX}{contest_id}:{ScoreboardView.FROZEN.value}"
        try:
            self._client.delete(official_key, frozen_key)
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to invalidate contest scoreboard cache.") from exc

    def ensure_results_group(self) -> None:
        try:
            self._client.xgroup_create(
                name=REDIS_STREAM_RESULTS,
                groupname=REDIS_CONSUMER_GROUP_LMS,
                id="0",
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise BrokerUnavailableError("Failed to create results consumer group.") from exc
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to create results consumer group.") from exc

    def read_results_batch(
        self,
        consumer_id: str,
        *,
        count: int = 10,
        block_ms: int = 2_000,
    ) -> list[tuple[str, dict[str, Any]]]:
        try:
            response = self._client.xreadgroup(
                groupname=REDIS_CONSUMER_GROUP_LMS,
                consumername=consumer_id,
                streams={REDIS_STREAM_RESULTS: ">"},
                count=count,
                block=block_ms,
            )
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to read grading results stream.") from exc
        if not response:
            return []
        parsed: list[tuple[str, dict[str, Any]]] = []
        for _stream_name, entries in response:
            parsed.extend(_parse_stream_payloads(entries))
        return parsed

    def ack_result(self, msg_id: str) -> None:
        try:
            self._client.xack(REDIS_STREAM_RESULTS, REDIS_CONSUMER_GROUP_LMS, msg_id)
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to acknowledge grading result message.") from exc

    def autoclaim_stale_results(
        self,
        consumer_id: str,
        *,
        min_idle_ms: int = DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
        count: int = 10,
    ) -> list[tuple[str, dict[str, Any]]]:
        try:
            result = self._client.xautoclaim(
                name=REDIS_STREAM_RESULTS,
                groupname=REDIS_CONSUMER_GROUP_LMS,
                consumername=consumer_id,
                min_idle_time=min_idle_ms,
                start_id="0-0",
                count=count,
            )
        except RedisError as exc:
            raise BrokerUnavailableError("Failed to autoclaim stale grading results.") from exc
        if not result or len(result) < 2:
            return []
        return _parse_stream_payloads(result[1])


def _parse_stream_payloads(entries: Iterable[Any]) -> list[tuple[str, dict[str, Any]]]:
    parsed: list[tuple[str, dict[str, Any]]] = []
    for entry in entries:
        if not entry or len(entry) < 2:
            continue
        msg_id, fields = entry[0], entry[1]
        if not isinstance(fields, dict):
            continue
        raw_payload = fields.get(REDIS_STREAM_PAYLOAD_FIELD)
        if raw_payload is None:
            continue
        decoded = json.loads(str(raw_payload))
        if isinstance(decoded, dict):
            parsed.append((str(msg_id), decoded))
    return parsed
