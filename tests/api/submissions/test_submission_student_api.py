from __future__ import annotations

import io
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.core.files.storage import FileSystemStorage
from rest_framework.test import APIClient

from reejudge.core.enums import (
    GradingStatus,
    JobPriority,
    LanguageCode,
    ShowCorrectness,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos import UploadBundleInputDTO
from reejudge.modules.bundles.repositories import TestcaseBundleRepository
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.problems.repositories import ProblemConfigRepository
from reejudge.modules.submissions.models import Submission

User = get_user_model()


class FakeApiBroker:
    def __init__(self) -> None:
        self.pending: dict[int, set[str]] = {}
        self.enqueued: list[tuple[JobPriority, dict[str, Any]]] = []
        self.running_jobs: set[str] = set()

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = 300,
    ) -> bool:
        slots = self.pending.setdefault(user_id, set())
        if len(slots) >= max_pending:
            return False
        slots.add(job_id)
        return True

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        self.pending.setdefault(user_id, set()).discard(job_id)

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        self.enqueued.append((priority, payload))
        return f"1700000000000-{len(self.enqueued)}"

    def get_running_status(self, job_id: str) -> str | None:
        return GradingStatus.RUNNING.value if job_id in self.running_jobs else None

    def invalidate_scoreboard(self, contest_id: int) -> None:
        return None


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.django_db
def test_student_submit_custom_run_polling_and_samples_api(
    tmp_path: Path,
    settings: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings.STORAGES = {  # type: ignore[attr-defined]
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(tmp_path)},
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
    broker = FakeApiBroker()
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.submission_service.RedisStreamsBrokerClient",
        lambda: broker,
    )
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.custom_run_service.RedisStreamsBrokerClient",
        lambda: broker,
    )
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.status_polling_service.RedisStreamsBrokerClient",
        lambda: broker,
    )

    learner_a = User.objects.create_user(username="stud_a", password="secret")
    learner_b = User.objects.create_user(username="stud_b", password="secret")
    staff = User.objects.create_user(username="stud_staff", password="secret", is_staff=True)

    no_tc = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@api_no_tc",
        course_id="course-v1:Org+CS101+2026",
        slug="api-no-tc",
    )
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@api_sub",
        course_id="course-v1:Org+CS101+2026",
        slug="api-sub",
        allowed_languages=[LanguageCode.CPP20.value],
        show_correctness=ShowCorrectness.PAST_DUE.value,
        due_date=utc_now() + timedelta(hours=3),
    )
    storage = DjangoBundleStorageAdapter(storage=FileSystemStorage(location=str(tmp_path)))
    BundleService(ProblemConfigRepository(), TestcaseBundleRepository(), storage).upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=staff.id,
            archive_bytes=_make_zip(
                {
                    "testdata/p_sample_1.in": b"1 2\n",
                    "testdata/p_sample_1.out": b"3\n",
                    "testdata/p_1.in": b"HIDDEN_IN\n",
                    "testdata/p_1.out": b"HIDDEN_OUT\n",
                }
            ),
        )
    )

    client = APIClient()
    client.force_authenticate(user=learner_a)

    no_tc_resp = client.post(
        f"/api/reejudge/v1/problems/{no_tc.id}/submissions/",
        {"language": "CPP20", "source_code": "int main(){}"},
        format="json",
    )
    assert no_tc_resp.status_code == 409
    assert no_tc_resp.json()["error"]["code"] == "NO_ACTIVE_TESTCASE_BUNDLE"

    bad_lang = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "PY312", "source_code": "print(1)"},
        format="json",
    )
    assert bad_lang.status_code == 400
    assert bad_lang.json()["error"]["code"] == "INVALID_LANGUAGE"

    sub_resp = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "CPP20", "source_code": "int main(){return 0;}"},
        format="json",
    )
    assert sub_resp.status_code == 202
    sub_body = sub_resp.json()
    assert sub_body["status"] == GradingStatus.QUEUED.value

    crun_resp = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/custom-runs/",
        {"language": "CPP20", "source_code": "int main(){return 0;}", "custom_input": "5\n"},
        format="json",
    )
    assert crun_resp.status_code == 202
    crun_body = crun_resp.json()

    rate_limited = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "CPP20", "source_code": "int main(){return 1;}"},
        format="json",
    )
    assert rate_limited.status_code == 429
    assert rate_limited.json()["error"]["code"] == "MAX_PENDING_JOBS_EXCEEDED"
    assert Submission.objects.count() == 1

    broker.running_jobs.add(sub_body["job_id"])
    running_resp = client.get(f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/status/")
    assert running_resp.status_code == 200
    assert running_resp.json()["status"] == GradingStatus.RUNNING.value

    GradingRun.objects.filter(id=sub_body["grading_run_id"]).update(
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
        details_json={"subtask_results": []},
    )
    masked_resp = client.get(f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/status/")
    assert masked_resp.status_code == 200
    assert masked_resp.json()["is_masked"] is True
    assert masked_resp.json()["verdict"] == "HIDDEN"
    assert masked_resp.json()["raw_score"] is None
    assert masked_resp.json()["details_json"] is None

    crun_status = client.get(f"/api/reejudge/v1/custom-runs/{crun_body['custom_run_id']}/status/")
    assert crun_status.status_code == 200
    assert crun_status.json()["status"] == GradingStatus.QUEUED.value

    hist_resp = client.get(f"/api/reejudge/v1/problems/{problem.id}/submissions/")
    assert hist_resp.status_code == 200
    assert len(hist_resp.json()["results"]) == 1

    samples_resp = client.get(f"/api/reejudge/v1/problems/{problem.id}/samples/")
    assert samples_resp.status_code == 200
    assert samples_resp.json()["results"] == [{"case_index": 1, "input": "1 2\n", "output": "3\n"}]
    assert "HIDDEN_IN" not in samples_resp.content.decode("utf-8")

    client.force_authenticate(user=learner_b)
    other_status = client.get(f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/status/")
    assert other_status.status_code == 403
    assert other_status.json()["error"]["code"] == "PERMISSION_DENIED"

    course_staff = User.objects.create_user(username="stud_course_staff", password="secret")
    course_staff.staff_course_ids = {"course-v1:Org+CS101+2026"}  # type: ignore[attr-defined]
    client.force_authenticate(user=course_staff)
    course_staff_status = client.get(
        f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/status/"
    )
    assert course_staff_status.status_code == 200
    assert course_staff_status.json()["is_masked"] is False
    course_staff_crun = client.get(
        f"/api/reejudge/v1/custom-runs/{crun_body['custom_run_id']}/status/"
    )
    assert course_staff_crun.status_code == 200

    client.force_authenticate(user=staff)
    staff_status = client.get(f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/status/")
    assert staff_status.status_code == 200
    assert staff_status.json()["is_masked"] is False
    assert staff_status.json()["verdict"] == Verdict.AC.value

    disabled_crun = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@no_crun",
        course_id="course-v1:Org+CS101+2026",
        slug="no-crun",
        allow_custom_run=False,
    )
    client.force_authenticate(user=learner_a)
    crun_denied = client.post(
        f"/api/reejudge/v1/problems/{disabled_crun.id}/custom-runs/",
        {"language": "CPP20", "source_code": "int main(){}"},
        format="json",
    )
    assert crun_denied.status_code == 403

    client.force_authenticate(user=learner_b)
    other_delete = client.delete(f"/api/reejudge/v1/custom-runs/{crun_body['custom_run_id']}/")
    assert other_delete.status_code == 403

    client.force_authenticate(user=learner_a)
    own_delete = client.delete(f"/api/reejudge/v1/custom-runs/{crun_body['custom_run_id']}/")
    assert own_delete.status_code == 204
    gone_status = client.get(f"/api/reejudge/v1/custom-runs/{crun_body['custom_run_id']}/status/")
    assert gone_status.status_code == 404

    # Submission detail endpoint: owner sees own source_code (with verdict masked),
    # other learner is denied, course staff & global staff see source_code + unmasked verdict.
    own_detail = client.get(f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/")
    assert own_detail.status_code == 200
    own_detail_body = own_detail.json()
    assert own_detail_body["submission_id"] == sub_body["submission_id"]
    assert own_detail_body["source_code"] == "int main(){return 0;}"
    assert own_detail_body["is_masked"] is True
    assert own_detail_body["verdict"] == "HIDDEN"
    assert own_detail_body["raw_score"] is None
    assert own_detail_body["details_json"] is None
    assert own_detail_body["problem_slug"] == problem.slug

    client.force_authenticate(user=learner_b)
    other_detail = client.get(f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/")
    assert other_detail.status_code == 403
    assert other_detail.json()["error"]["code"] == "PERMISSION_DENIED"

    client.force_authenticate(user=course_staff)
    staff_detail = client.get(f"/api/reejudge/v1/submissions/{sub_body['submission_id']}/")
    assert staff_detail.status_code == 200
    staff_detail_body = staff_detail.json()
    assert staff_detail_body["source_code"] == "int main(){return 0;}"
    assert staff_detail_body["is_masked"] is False
    assert staff_detail_body["verdict"] == Verdict.AC.value

    missing_detail = client.get("/api/reejudge/v1/submissions/999999/")
    assert missing_detail.status_code == 404
    assert missing_detail.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
