from __future__ import annotations

import contextlib
import json
import os
import uuid
from typing import Any

import pytest
import redis
from django.contrib.auth import get_user_model
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError
from rest_framework.test import APIClient

from reejudge.core.constants import (
    REDIS_KEY_STATUS_CACHE_PREFIX,
    REDIS_STREAM_JOBS_HIGH,
    REDIS_STREAM_JOBS_LOW,
    REDIS_STREAM_JOBS_NORMAL,
    REDIS_STREAM_PAYLOAD_FIELD,
)
from reejudge.core.enums import GradingStatus, LanguageCode, ProblemMode
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.models import Submission

User = get_user_model()

_HOST_REDIS_URL = "redis://oj_host:dev_host_pass@127.0.0.1:6380/0"
_WORKER_REDIS_URL = "redis://oj_worker:dev_worker_pass@127.0.0.1:6380/0"


def _connect_redis(url: str) -> redis.Redis[str]:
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


def _read_stream_job_by_id(
    worker_redis: redis.Redis[str],
    stream: str,
    target_job_id: str,
) -> dict[str, Any]:
    group = f"inspect-{uuid.uuid4().hex[:8]}"
    with contextlib.suppress(ResponseError):
        worker_redis.xgroup_create(stream, group, id="0", mkstream=True)
    entries = worker_redis.xreadgroup(group, "inspector", {stream: ">"}, count=200)
    for _, messages in entries:
        for _, fields in messages:
            raw = fields.get(REDIS_STREAM_PAYLOAD_FIELD)
            if raw is None:
                continue
            payload: dict[str, Any] = json.loads(raw)
            if payload.get("job_id") == target_job_id:
                return payload
    raise AssertionError(f"job_id {target_job_id} not found in stream {stream}")


def _seed_problem(mode: str, *, max_attempts: int | None = None) -> ProblemConfig:
    suffix = uuid.uuid4().hex[:8]
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:Org+CS101+2026+type@reejudge+block@live_{suffix}",
        course_id="course-v1:Org+CS101+2026",
        slug=f"live-{suffix}",
        mode=mode,
        allowed_languages=[LanguageCode.CPP20.value, LanguageCode.PY312.value],
        max_attempts=max_attempts,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="a" * 64,
        storage_path=f"reejudge/bundles/{problem.id}/{'a' * 64}.zip",
        archive_size_bytes=512,
        file_count=3,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    spec = problem.effective_grading_spec
    spec.active_bundle = bundle
    spec.save(update_fields=["active_bundle"])
    return problem


@pytest.mark.redis
@pytest.mark.integration
@pytest.mark.django_db
def test_live_redis_submission_enqueue_rate_limit_running_overlay_and_max_attempts(
    settings: object,
) -> None:
    host_url = os.environ.get("REEJUDGE_TEST_REDIS_URL", _HOST_REDIS_URL)
    worker_url = os.environ.get("REEJUDGE_TEST_WORKER_REDIS_URL", _WORKER_REDIS_URL)
    _connect_redis(host_url)
    worker_redis = _connect_redis(worker_url)

    settings.REEJUDGE_REDIS_URL = host_url  # type: ignore[attr-defined]
    settings.REEJUDGE_MAX_PENDING_JOBS_PER_USER = 2  # type: ignore[attr-defined]

    exam_problem = _seed_problem(ProblemMode.EXAM.value)
    practice_problem = _seed_problem(ProblemMode.PRACTICE.value)
    quota_problem = _seed_problem(ProblemMode.PRACTICE.value, max_attempts=1)

    learner_exam = User.objects.create_user(username=f"live_e_{uuid.uuid4().hex[:6]}", password="x")
    learner_prac = User.objects.create_user(username=f"live_p_{uuid.uuid4().hex[:6]}", password="x")
    learner_spam = User.objects.create_user(username=f"live_s_{uuid.uuid4().hex[:6]}", password="x")
    learner_quota = User.objects.create_user(
        username=f"live_q_{uuid.uuid4().hex[:6]}", password="x"
    )
    staff = User.objects.create_user(
        username=f"live_adm_{uuid.uuid4().hex[:6]}",
        password="x",
        is_staff=True,
    )

    client = APIClient()

    client.force_authenticate(user=learner_exam)
    exam_resp = client.post(
        f"/api/reejudge/v1/problems/{exam_problem.id}/submissions/",
        {"language": "CPP20", "source_code": "int main(){return 0;}"},
        format="json",
    )
    assert exam_resp.status_code == 202
    exam_body = exam_resp.json()
    assert exam_body["status"] == GradingStatus.QUEUED.value
    uuid.UUID(exam_body["job_id"])

    exam_payload = _read_stream_job_by_id(worker_redis, REDIS_STREAM_JOBS_HIGH, exam_body["job_id"])
    assert exam_payload["schema_version"] == 1
    assert exam_payload["problem_id"] == exam_problem.id
    for pii_field in ("user_id", "username", "email", "course_id"):
        assert pii_field not in exam_payload

    worker_redis.set(
        f"{REDIS_KEY_STATUS_CACHE_PREFIX}{exam_body['job_id']}",
        GradingStatus.RUNNING.value,
        ex=180,
    )
    status_resp = client.get(f"/api/reejudge/v1/submissions/{exam_body['submission_id']}/status/")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == GradingStatus.RUNNING.value

    client.force_authenticate(user=learner_prac)
    prac_resp = client.post(
        f"/api/reejudge/v1/problems/{practice_problem.id}/submissions/",
        {"language": "PY312", "source_code": "print(1)"},
        format="json",
    )
    assert prac_resp.status_code == 202
    _read_stream_job_by_id(worker_redis, REDIS_STREAM_JOBS_NORMAL, prac_resp.json()["job_id"])

    crun_resp = client.post(
        f"/api/reejudge/v1/problems/{practice_problem.id}/custom-runs/",
        {"language": "PY312", "source_code": "print(2)", "custom_input": "10\n"},
        format="json",
    )
    assert crun_resp.status_code == 202
    crun_payload = _read_stream_job_by_id(
        worker_redis,
        REDIS_STREAM_JOBS_LOW,
        crun_resp.json()["job_id"],
    )
    assert crun_payload["bundle_sha256"] is None

    client.force_authenticate(user=staff)
    rejudge_resp = client.post(
        f"/api/reejudge/v1/admin/submissions/{exam_body['submission_id']}/rejudge/"
    )
    assert rejudge_resp.status_code == 202
    _read_stream_job_by_id(worker_redis, REDIS_STREAM_JOBS_LOW, rejudge_resp.json()["job_id"])

    client.force_authenticate(user=learner_spam)
    before_spam_count = Submission.objects.count()
    statuses = [
        client.post(
            f"/api/reejudge/v1/problems/{practice_problem.id}/submissions/",
            {"language": "PY312", "source_code": f"print({i})"},
            format="json",
        ).status_code
        for i in range(5)
    ]
    assert statuses == [202, 202, 429, 429, 429]
    assert Submission.objects.count() == before_spam_count + 2

    client.force_authenticate(user=learner_quota)
    first_q = client.post(
        f"/api/reejudge/v1/problems/{quota_problem.id}/submissions/",
        {"language": "PY312", "source_code": "print(1)"},
        format="json",
    )
    assert first_q.status_code == 202
    second_q = client.post(
        f"/api/reejudge/v1/problems/{quota_problem.id}/submissions/",
        {"language": "PY312", "source_code": "print(2)"},
        format="json",
    )
    assert second_q.status_code == 403
    assert second_q.json()["error"]["code"] == "MAX_ATTEMPTS_EXCEEDED"
