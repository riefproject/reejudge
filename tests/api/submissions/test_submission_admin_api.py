from __future__ import annotations

import io
from datetime import timedelta
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from reejudge.core.enums import GradingStatus, JobPriority, LanguageCode, Verdict
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.models import CustomRun, Submission
from reejudge.modules.submissions.repositories import (
    CustomRunRepository,
    SubmissionReadModelRepository,
    SubmissionRepository,
)

User = get_user_model()


class FakeAdminBroker:
    def __init__(self) -> None:
        self.enqueued: list[tuple[JobPriority, dict[str, Any]]] = []

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = 300,
    ) -> bool:
        return True

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        return None

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        self.enqueued.append((priority, payload))
        return f"1700000000000-{len(self.enqueued)}"

    def get_running_status(self, job_id: str) -> str | None:
        return None

    def invalidate_scoreboard(self, contest_id: int) -> None:
        return None


@pytest.mark.django_db
def test_admin_course_submissions_rejudge_and_cleanup_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = FakeAdminBroker()
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.rejudge_service.RedisStreamsBrokerClient",
        lambda: broker,
    )

    learner = User.objects.create_user(username="adm_learner", password="secret")
    staff = User.objects.create_user(username="adm_staff", password="secret", is_staff=True)

    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@adm_sub",
        course_id="course-v1:Org+CS101+2026",
        slug="adm-sub",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="1" * 64,
        storage_path="reejudge/bundles/1/1.zip",
        archive_size_bytes=256,
        file_count=3,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=staff.id,
    )
    spec = problem.effective_grading_spec
    spec.active_bundle = bundle
    spec.save(update_fields=["active_bundle"])

    out = SubmissionRepository().create_official_submission_with_run(
        problem_id=problem.id,
        course_id=problem.course_id,
        user_id=learner.id,
        language=LanguageCode.CPP20.value,
        source_code="int main(){return 0;}",
        source_size_bytes=21,
        source_sha256="2" * 64,
        bundle_id=bundle.id,
        job_id="12345678-1234-1234-1234-123456789012",
        priority=JobPriority.NORMAL.value,
        is_late=False,
        is_staff_submission=False,
        submitted_at=utc_now(),
    )
    GradingRun.objects.filter(id=out.grading_run_id).update(
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    SubmissionReadModelRepository().backfill_for_course(problem.course_id)

    client = APIClient()
    client.force_authenticate(user=learner)

    list_url = f"/api/reejudge/v1/admin/courses/{problem.course_id}/submissions/"
    assert client.get(list_url).status_code == 403
    assert (
        client.post(f"/api/reejudge/v1/admin/submissions/{out.submission_id}/rejudge/").status_code
        == 403
    )
    assert client.post(f"/api/reejudge/v1/admin/problems/{problem.id}/rejudge/").status_code == 403

    client.force_authenticate(user=staff)

    list_resp = client.get(
        list_url,
        {"problem_id": problem.id, "verdict": Verdict.AC.value, "include_source": "true"},
    )
    assert list_resp.status_code == 200
    items = list_resp.json()["results"]
    assert len(items) == 1
    assert items[0]["source_code"] == "int main(){return 0;}"

    single_resp = client.post(f"/api/reejudge/v1/admin/submissions/{out.submission_id}/rejudge/")
    assert single_resp.status_code == 202
    assert single_resp.json()["run_no"] == 2
    assert broker.enqueued[-1][0] == JobPriority.LOW

    bulk_resp = client.post(f"/api/reejudge/v1/admin/problems/{problem.id}/rejudge/")
    assert bulk_resp.status_code == 202
    assert bulk_resp.json()["total_rejudged"] == 1
    assert len(bulk_resp.json()["grading_run_ids"]) == 1

    old_crun = CustomRunRepository().create_custom_run(
        job_id="cccccccc-cccc-cccc-cccc-cccccccccccc",
        problem_id=problem.id,
        user_id=learner.id,
        language=LanguageCode.PY312.value,
        source_code="print(1)",
        custom_input="",
    )
    fresh_crun = CustomRunRepository().create_custom_run(
        job_id="dddddddd-dddd-dddd-dddd-dddddddddddd",
        problem_id=problem.id,
        user_id=learner.id,
        language=LanguageCode.PY312.value,
        source_code="print(2)",
        custom_input="",
    )
    CustomRun.objects.filter(id=old_crun.custom_run_id).update(
        created_at=utc_now() - timedelta(days=15)
    )

    stdout = io.StringIO()
    call_command("reejudge_cleanup_runs", days=14, stdout=stdout)
    assert "Deleted 1 custom run(s)" in stdout.getvalue()
    assert not CustomRun.objects.filter(id=old_crun.custom_run_id).exists()
    assert CustomRun.objects.filter(id=fresh_crun.custom_run_id).exists()
    assert Submission.objects.filter(id=out.submission_id).exists()


@pytest.mark.django_db
def test_swagger_schema_includes_submission_endpoints() -> None:
    resp = APIClient().get("/api/reejudge/v1/schema/")
    assert resp.status_code == 200
    schema = resp.content.decode("utf-8")
    for path in (
        "/api/reejudge/v1/problems/{problem_id}/submissions/",
        "/api/reejudge/v1/problems/{problem_id}/custom-runs/",
        "/api/reejudge/v1/problems/{problem_id}/samples/",
        "/api/reejudge/v1/submissions/{submission_id}/status/",
        "/api/reejudge/v1/custom-runs/{custom_run_id}/status/",
        "/api/reejudge/v1/admin/courses/{course_id}/submissions/",
        "/api/reejudge/v1/admin/submissions/{submission_id}/rejudge/",
        "/api/reejudge/v1/admin/problems/{problem_id}/rejudge/",
    ):
        assert path in schema
