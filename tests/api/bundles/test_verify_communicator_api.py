from __future__ import annotations

import io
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
    JobKind,
    JobPriority,
    ProblemGradingType,
    Verdict,
)
from reejudge.modules.bundles.controllers.bundle_admin_controller import (
    AdminBundleUploadController,
)
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.grading.dtos import (
    CheckerVerificationResultPayloadDTO,
    GradingResultMessageDTO,
    TelemetryPayloadDTO,
)
from reejudge.modules.grading.interfaces import InMemoryGradePublisher
from reejudge.modules.grading.processors import GradingResultProcessor
from reejudge.modules.problems.models.problem_config_model import ProblemConfig


def _make_zip_upload(files: dict[str, bytes], name: str = "tc.zip") -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, content in files.items():
            zf.writestr(fname, content)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="application/zip")


@pytest.mark.django_db(transaction=True)
def test_upload_interactive_enqueues_high_verify_communicator_and_activates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        user_model = get_user_model()
        staff = user_model.objects.create_user(username="staff_vcomm", password="pw", is_staff=True)
        problem = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@vcomm1",
            course_id="course-v1:Polban+CS101+2026",
            slug="vcomm1",
            grading_type=ProblemGradingType.INTERACTIVE.value,
        )

        broker = InMemoryStreamsBroker()
        original_init = AdminBundleUploadController.__init__

        def _patched_init(self: AdminBundleUploadController, **kwargs: object) -> None:
            kwargs["service"] = BundleService(broker=broker)
            original_init(self, **kwargs)

        monkeypatch.setattr(AdminBundleUploadController, "__init__", _patched_init)

        client = APIClient()
        client.force_authenticate(user=staff)
        url = f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/"

        r1 = client.post(
            url,
            {
                "file": _make_zip_upload(
                    {
                        "guess_1.in": b"42\n",
                        "communicator.cpp": b"int main() { return 0; }\n",
                    }
                )
            },
            format="multipart",
        )
        assert r1.status_code == 202
        b1_id = r1.data["id"]
        assert r1.data["verification_status"] == BundleVerificationStatus.VERIFYING.value
        assert r1.data["is_active"] is False

        assert len(broker.jobs) == 1
        priority, _, job_payload = broker.jobs[0]
        assert priority == JobPriority.HIGH
        assert job_payload["job_kind"] == JobKind.VERIFY_COMMUNICATOR.value
        assert job_payload["grading_type"] == "BLACKBOX_INTERACTIVE"
        assert job_payload["language"] == "CPP20"
        assert job_payload["bundle_id"] == b1_id

        processor = GradingResultProcessor(
            broker=broker,
            grade_publisher=InMemoryGradePublisher(),
        )
        res = processor.process_message(
            GradingResultMessageDTO(
                schema_version=1,
                job_id=str(job_payload["job_id"]),
                idempotency_key=f"bundle:{b1_id}",
                job_kind=JobKind.VERIFY_COMMUNICATOR.value,
                submission_id=None,
                grading_run_id=None,
                custom_run_id=None,
                bundle_id=b1_id,
                status=GradingStatus.GRADED.value,
                verdict=Verdict.AC.value,
                raw_score=None,
                max_time_ms=None,
                max_memory_kb=None,
                details=None,
                custom_run_result=None,
                checker_verification_result=CheckerVerificationResultPayloadDTO(
                    passed=True,
                    log="Communicator compiled cleanly.",
                ),
                telemetry=TelemetryPayloadDTO(100, 102, 100, 0, 110, "w-1", False),
            )
        )
        assert res.should_ack is True

        bundle = TestcaseBundle.objects.get(id=b1_id)
        assert bundle.verification_status == BundleVerificationStatus.READY.value
        problem.refresh_from_db()
        assert problem.active_bundle_id == b1_id

        # Second bundle with failing communicator preserves old active_bundle_id.
        r2 = client.post(
            url,
            {
                "file": _make_zip_upload(
                    {
                        "guess_1.in": b"99\n",
                        "communicator.cpp": b"broken(",
                    }
                )
            },
            format="multipart",
        )
        assert r2.status_code == 202
        b2_id = r2.data["id"]
        _, _, job2 = broker.jobs[1]

        processor.process_message(
            GradingResultMessageDTO(
                schema_version=1,
                job_id=str(job2["job_id"]),
                idempotency_key=f"bundle:{b2_id}",
                job_kind=JobKind.VERIFY_COMMUNICATOR.value,
                submission_id=None,
                grading_run_id=None,
                custom_run_id=None,
                bundle_id=b2_id,
                status=GradingStatus.GRADED.value,
                verdict=Verdict.CE.value,
                raw_score=None,
                max_time_ms=None,
                max_memory_kb=None,
                details=None,
                custom_run_result=None,
                checker_verification_result=CheckerVerificationResultPayloadDTO(
                    passed=False,
                    log="error: expected ';'",
                ),
                telemetry=TelemetryPayloadDTO(100, 102, 80, 0, 90, "w-1", False),
            )
        )
        bundle2 = TestcaseBundle.objects.get(id=b2_id)
        assert bundle2.verification_status == BundleVerificationStatus.FAILED.value
        assert "expected" in bundle2.verification_log
        problem.refresh_from_db()
        assert problem.active_bundle_id == b1_id
