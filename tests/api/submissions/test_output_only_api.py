from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import (
    BundleVerificationStatus,
    GradingStatus,
    ProblemGradingType,
)
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.models import Submission

User = get_user_model()


def _make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


@pytest.mark.django_db
def test_output_only_inputs_download_and_zip_or_json_submission(tmp_path: Path) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        staff = User.objects.create_user(username="oo_staff", password="pw", is_staff=True)
        learner = User.objects.create_user(username="oo_learner", password="pw")
        problem = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@oo1",
            course_id="course-v1:Polban+CS101+2026",
            slug="oo1",
            grading_type=ProblemGradingType.OUTPUT_ONLY.value,
        )
        raw_zip = _make_zip(
            {
                "testdata/oo_1.in": b"1 2\n",
                "testdata/oo_1.out": b"3\n",
                "testdata/oo_2.in": b"10 20\n",
                "testdata/oo_2.out": b"30\n",
            }
        )
        bundle_dto = BundleService(broker=InMemoryStreamsBroker()).upload_bundle(
            type(
                "UploadDTO",
                (),
                {
                    "problem_id": problem.id,
                    "uploaded_by_user_id": staff.id,
                    "archive_bytes": raw_zip,
                    "subtask_points": None,
                },
            )()
        )
        assert bundle_dto.verification_status == BundleVerificationStatus.READY.value
        assert TestcaseBundle.objects.filter(problem=problem).count() == 1

        client = APIClient()
        client.force_authenticate(user=learner)

        # 1) Public inputs ZIP contains only .in files (no .out).
        inputs_resp = client.get(f"/api/reejudge/v1/problems/{problem.id}/output-only-inputs/")
        assert inputs_resp.status_code == 200
        assert inputs_resp["Content-Type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(inputs_resp.content), "r") as zf:
            assert sorted(zf.namelist()) == ["oo_1.in", "oo_2.in"]
            assert zf.read("oo_1.in") == b"1 2\n"

        # 2) Submit via JSON outputs map.
        submit_url = f"/api/reejudge/v1/problems/{problem.id}/submissions/"
        json_resp = client.post(
            submit_url,
            {"outputs": {"oo_1.out": "3\n", "oo_2.out": "30\n"}},
            format="json",
        )
        assert json_resp.status_code == 202
        sub = Submission.objects.select_related("source").get(id=json_resp.data["submission_id"])
        assert json.loads(sub.source.source_code) == {"oo_1.out": "3\n", "oo_2.out": "30\n"}

        # 3) Submit via multipart ZIP file.
        ans_zip = _make_zip({"oo_1.out": b"3\n", "oo_2.out": b"30\n"})
        upload = SimpleUploadedFile("outputs.zip", ans_zip, content_type="application/zip")
        zip_resp = client.post(submit_url, {"file": upload}, format="multipart")
        assert zip_resp.status_code == 202
        assert zip_resp.data["status"] in (
            GradingStatus.QUEUED.value,
            GradingStatus.PENDING_ENQUEUE.value,
        )

        # 4) Batch problem rejects output-only inputs download.
        batch_prob = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@batch1",
            course_id="course-v1:Polban+CS101+2026",
            slug="batch1",
            grading_type=ProblemGradingType.BATCH.value,
        )
        bad_dl = client.get(f"/api/reejudge/v1/problems/{batch_prob.id}/output-only-inputs/")
        assert bad_dl.status_code == 400
        assert bad_dl.json()["error"]["code"] == "INVALID_PAYLOAD"
