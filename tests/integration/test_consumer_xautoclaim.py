from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

import pytest
import redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import REDIS_STREAM_PAYLOAD_FIELD, REDIS_STREAM_RESULTS
from reejudge.core.enums import GradeSyncStatus, GradingStatus, JobKind, Verdict
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.grading.dtos import GradingResultMessageDTO
from reejudge.modules.grading.interfaces import InMemoryGradePublisher
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.grading.processors import GradingResultProcessor
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.models.submission_model import Submission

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


class _MockRedisClient:
    def __init__(self) -> None:
        self.created_groups: list[tuple[str, str]] = []
        self.acked: list[tuple[str, str, str]] = []
        self.raise_busygroup: bool = False
        self.read_response: list[Any] = []
        self.autoclaim_response: list[Any] = ["0-0", []]

    def xgroup_create(self, *, name: str, groupname: str, id: str, mkstream: bool) -> str:
        del id, mkstream
        if self.raise_busygroup:
            raise ResponseError("BUSYGROUP Consumer Group name already exists")
        self.created_groups.append((name, groupname))
        return "OK"

    def xreadgroup(
        self,
        *,
        groupname: str,
        consumername: str,
        streams: dict[str, str],
        count: int,
        block: int,
    ) -> list[Any]:
        del groupname, consumername, streams, count, block
        return self.read_response

    def xack(self, name: str, groupname: str, *ids: str) -> int:
        for msg_id in ids:
            self.acked.append((name, groupname, msg_id))
        return len(ids)

    def xautoclaim(
        self,
        *,
        name: str,
        groupname: str,
        consumername: str,
        min_idle_time: int,
        start_id: str,
        count: int,
    ) -> list[Any]:
        del name, groupname, consumername, min_idle_time, start_id, count
        return self.autoclaim_response


def test_broker_consumer_methods_handle_busygroup_read_autoclaim_and_ack() -> None:
    mock = _MockRedisClient()
    broker = RedisStreamsBrokerClient(redis_client=mock)  # type: ignore[arg-type]

    broker.ensure_results_group()
    assert mock.created_groups == [(REDIS_STREAM_RESULTS, "lms-consumers")]

    mock.raise_busygroup = True
    broker.ensure_results_group()  # Must suppress BUSYGROUP cleanly.

    payload = {"job_id": "job-x1", "status": "GRADED"}
    mock.read_response = [
        (REDIS_STREAM_RESULTS, [("10-0", {REDIS_STREAM_PAYLOAD_FIELD: json.dumps(payload)})])
    ]
    batch = broker.read_results_batch("c1")
    assert batch == [("10-0", payload)]

    mock.autoclaim_response = [
        "0-0",
        [("11-0", {REDIS_STREAM_PAYLOAD_FIELD: json.dumps(payload)})],
        [],
    ]
    reclaimed = broker.autoclaim_stale_results("c2", min_idle_ms=60_000)
    assert reclaimed == [("11-0", payload)]

    broker.ack_result("11-0")
    assert mock.acked == [(REDIS_STREAM_RESULTS, "lms-consumers", "11-0")]


@pytest.mark.redis
@pytest.mark.django_db(transaction=True)
def test_live_redis_consumer_xautoclaim_recovers_unacked_result() -> None:
    client = _connect_host_redis()
    broker = RedisStreamsBrokerClient(redis_client=client)
    broker.ensure_results_group()

    slug = f"xac-{uuid.uuid4().hex[:8]}"
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:Polban+CS101+2026+type@reejudge+block@{slug}",
        course_id="course-v1:Polban+CS101+2026",
        slug=slug,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="f" * 64,
        storage_path=f"bundles/{slug}/fff.zip",
        archive_size_bytes=128,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=88,
        language="PY312",
    )
    job_id = str(uuid.uuid4())
    run = GradingRun.objects.create(
        job_id=job_id,
        submission=sub,
        bundle=bundle,
        run_no=1,
        status=GradingStatus.QUEUED.value,
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])

    raw_msg = {
        "schema_version": 1,
        "job_id": job_id,
        "idempotency_key": f"{sub.id}:{run.id}",
        "job_kind": JobKind.SUBMIT.value,
        "submission_id": sub.id,
        "grading_run_id": run.id,
        "custom_run_id": None,
        "bundle_id": None,
        "status": GradingStatus.GRADED.value,
        "verdict": Verdict.AC.value,
        "raw_score": 100.0,
        "max_time_ms": 12,
        "max_memory_kb": 1024,
        "details": {"compilation_output": "", "test_data_results": [], "subtask_results": []},
        "custom_run_result": None,
        "checker_verification_result": None,
        "telemetry": {
            "enqueued_at_ms": 1000,
            "picked_up_at_ms": 1010,
            "compile_ms": 0,
            "execution_ms": 12,
            "worker_finished_at_ms": 1030,
            "worker_id": "worker-live",
            "pch_used": False,
        },
    }
    msg_id = str(
        client.xadd(REDIS_STREAM_RESULTS, {REDIS_STREAM_PAYLOAD_FIELD: json.dumps(raw_msg)})
    )

    # Consumer-1 reads without acknowledging, simulating a mid-flight crash.
    read_c1 = broker.read_results_batch(f"c1-{uuid.uuid4().hex[:6]}", count=50, block_ms=200)
    assert any(mid == msg_id for mid, _ in read_c1)

    time.sleep(0.08)

    # Consumer-2 reclaims the idle PEL entry and finishes processing idempotently.
    reclaimed = broker.autoclaim_stale_results(
        f"c2-{uuid.uuid4().hex[:6]}",
        min_idle_ms=50,
        count=50,
    )
    matched = [(mid, data) for mid, data in reclaimed if mid == msg_id]
    assert len(matched) == 1

    publisher = InMemoryGradePublisher()
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)
    res = processor.process_message(GradingResultMessageDTO.from_dict(matched[0][1]))
    assert res.should_ack is True
    broker.ack_result(msg_id)

    run.refresh_from_db()
    assert run.status == GradingStatus.GRADED.value
    assert run.grade_sync_status == GradeSyncStatus.SYNCED.value
    assert len(publisher.published_scores) == 1
