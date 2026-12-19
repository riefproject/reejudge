from __future__ import annotations

import json
from typing import Any

import pytest
from redis.exceptions import NoScriptError
from redis.exceptions import TimeoutError as RedisTimeoutError

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import (
    REDIS_STREAM_JOBS_HIGH,
    REDIS_STREAM_JOBS_LOW,
    REDIS_STREAM_JOBS_NORMAL,
    REDIS_STREAM_MAXLEN,
    REDIS_STREAM_PAYLOAD_FIELD,
)
from reejudge.core.enums import JobPriority
from reejudge.core.errors.exceptions import BrokerUnavailableError


class FakeRedisClient:
    def __init__(self) -> None:
        self.loaded_scripts: list[str] = []
        self.xadd_calls: list[tuple[str, dict[str, str], int, bool]] = []
        self.zrem_calls: list[tuple[str, str]] = []
        self.deleted_keys: list[tuple[str, ...]] = []
        self.kv: dict[str, str] = {}
        self.evalsha_results: list[int | Exception] = []
        self.raise_on_xadd: Exception | None = None
        self.raise_on_get: Exception | None = None

    def script_load(self, script: str) -> str:
        self.loaded_scripts.append(script)
        return f"sha-{len(self.loaded_scripts)}"

    def evalsha(self, sha: str, numkeys: int, *keys_and_args: object) -> int:
        if not self.evalsha_results:
            return 1
        outcome = self.evalsha_results.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def xadd(
        self,
        name: str,
        fields: dict[str, str],
        *,
        maxlen: int,
        approximate: bool,
    ) -> str:
        if self.raise_on_xadd is not None:
            raise self.raise_on_xadd
        self.xadd_calls.append((name, fields, maxlen, approximate))
        return "1700000000000-0"

    def zrem(self, name: str, member: str) -> int:
        self.zrem_calls.append((name, member))
        return 1

    def get(self, name: str) -> str | None:
        if self.raise_on_get is not None:
            raise self.raise_on_get
        return self.kv.get(name)

    def delete(self, *names: str) -> int:
        self.deleted_keys.append(names)
        return len(names)


@pytest.mark.parametrize(
    ("priority", "expected_stream"),
    [
        (JobPriority.HIGH, REDIS_STREAM_JOBS_HIGH),
        (JobPriority.NORMAL, REDIS_STREAM_JOBS_NORMAL),
        (JobPriority.LOW, REDIS_STREAM_JOBS_LOW),
    ],
)
def test_enqueue_job_routes_priority_and_serializes_payload(
    priority: JobPriority,
    expected_stream: str,
) -> None:
    fake = FakeRedisClient()
    broker = RedisStreamsBrokerClient(redis_client=fake)  # type: ignore[arg-type]

    payload: dict[str, Any] = {"job_id": "job-123", "problem_id": 10}
    msg_id = broker.enqueue_job(priority, payload)

    assert msg_id == "1700000000000-0"
    assert len(fake.xadd_calls) == 1
    stream, fields, maxlen, approx = fake.xadd_calls[0]
    assert stream == expected_stream
    assert json.loads(fields[REDIS_STREAM_PAYLOAD_FIELD]) == payload
    assert maxlen == REDIS_STREAM_MAXLEN
    assert approx is True


def test_reserve_pending_slot_recovers_from_noscript_and_handles_rejection() -> None:
    fake = FakeRedisClient()
    fake.evalsha_results = [NoScriptError("NOSCRIPT"), 1, 0]
    broker = RedisStreamsBrokerClient(redis_client=fake)  # type: ignore[arg-type]

    assert broker.reserve_pending_slot(user_id=7, job_id="j1", now_sec=1000, max_pending=2) is True
    assert len(fake.loaded_scripts) == 2

    assert broker.reserve_pending_slot(user_id=7, job_id="j3", now_sec=1001, max_pending=2) is False


def test_broker_handles_redis_timeouts_and_cache_degradation() -> None:
    fake = FakeRedisClient()
    fake.raise_on_xadd = RedisTimeoutError("timed out")
    fake.raise_on_get = RedisTimeoutError("timed out")
    broker = RedisStreamsBrokerClient(redis_client=fake)  # type: ignore[arg-type]

    with pytest.raises(BrokerUnavailableError):
        broker.enqueue_job(JobPriority.HIGH, {"job_id": "j1"})

    assert broker.get_running_status("j1") is None

    fake.raise_on_get = None
    fake.kv["oj:status_cache:j1"] = "RUNNING"
    assert broker.get_running_status("j1") == "RUNNING"

    broker.release_pending_slot(user_id=7, job_id="j1")
    assert fake.zrem_calls == [("oj:pending:user:7", "j1")]

    broker.invalidate_scoreboard(contest_id=9)
    assert fake.deleted_keys == [("oj:scoreboard:9:OFFICIAL", "oj:scoreboard:9:FROZEN")]
