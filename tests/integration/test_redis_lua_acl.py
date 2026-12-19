from __future__ import annotations

import os
import uuid

import pytest
import redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.enums import JobPriority

_DEFAULT_HOST_URL = "redis://oj_host:dev_host_pass@127.0.0.1:6380/0"


def _connect_host_redis() -> redis.Redis[str]:
    url = os.environ.get("REEJUDGE_TEST_REDIS_URL", _DEFAULT_HOST_URL)
    client: redis.Redis[str] = redis.Redis.from_url(
        url,
        decode_responses=True,
        socket_timeout=1.5,
        socket_connect_timeout=1.5,
    )
    try:
        client.ping()
    except (RedisConnectionError, RedisTimeoutError, ResponseError) as exc:
        pytest.skip(f"reejudge-redis is not reachable at {url}: {exc}")
    return client


@pytest.mark.redis
def test_live_redis_lua_pending_guard_stale_cleanup_and_acl() -> None:
    client = _connect_host_redis()
    broker = RedisStreamsBrokerClient(redis_client=client)

    user_id = 900_000 + (uuid.uuid4().int % 90_000)
    j1, j2, j3 = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    now = 1_766_078_400

    assert broker.reserve_pending_slot(user_id=user_id, job_id=j1, now_sec=now, max_pending=2)
    assert broker.reserve_pending_slot(user_id=user_id, job_id=j2, now_sec=now, max_pending=2)
    assert not broker.reserve_pending_slot(user_id=user_id, job_id=j3, now_sec=now, max_pending=2)

    # Stale entries older than 300s must be pruned automatically by the Lua script.
    assert broker.reserve_pending_slot(
        user_id=user_id,
        job_id=j3,
        now_sec=now + 301,
        max_pending=2,
        ttl_sec=300,
    )

    broker.release_pending_slot(user_id=user_id, job_id=j3)
    broker.release_pending_slot(user_id=user_id, job_id=j3)

    msg_id = broker.enqueue_job(JobPriority.HIGH, {"job_id": j1, "probe": True})
    assert "-" in msg_id

    with pytest.raises(ResponseError, match="NOPERM"):
        client.flushall()

    with pytest.raises(ResponseError, match="NOPERM"):
        client.config_get("maxmemory")
