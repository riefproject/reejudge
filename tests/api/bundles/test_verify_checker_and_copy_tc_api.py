from __future__ import annotations

import ast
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
    ScoringStyle,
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

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_zip_upload(files: dict[str, bytes], name: str = "tc.zip") -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, content in files.items():
            zf.writestr(fname, content)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="application/zip")


@pytest.mark.django_db(transaction=True)
def test_upload_scorer_enqueues_high_verify_checker_and_consumer_activates_or_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        user_model = get_user_model()
        staff = user_model.objects.create_user(username="staff_vc", password="pw", is_staff=True)
        problem = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@vc1",
            course_id="course-v1:Polban+CS101+2026",
            slug="vc1",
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

        # 1) Upload clean bundle v1 -> 201 READY & active.
        r1 = client.post(
            url,
            {"file": _make_zip_upload({"vc_1.in": b"1\n", "vc_1.out": b"2\n"})},
            format="multipart",
        )
        assert r1.status_code == 201
        v1_id = r1.data["id"]

        # 2) Upload bundle v2 with scorer.cpp -> 202 VERIFYING, old active preserved, HIGH queued.
        r2 = client.post(
            url,
            {
                "file": _make_zip_upload(
                    {
                        "vc_1.in": b"1\n",
                        "vc_1.out": b"2\n",
                        "helpers/scorer.cpp": b"int main(){return 0;}\n",
                    }
                )
            },
            format="multipart",
        )
        assert r2.status_code == 202
        assert r2.data["verification_status"] == BundleVerificationStatus.VERIFYING.value
        assert r2.data["is_active"] is False
        v2_id = r2.data["id"]

        problem.refresh_from_db()
        assert problem.active_bundle_id == v1_id
        assert len(broker.jobs) == 1
        priority, _, job_payload = broker.jobs[0]
        assert priority == JobPriority.HIGH
        assert job_payload["job_kind"] == JobKind.VERIFY_CHECKER.value
        assert job_payload["bundle_id"] == v2_id
        assert job_payload["language"] == "CPP20"

        processor = GradingResultProcessor(
            broker=broker,
            grade_publisher=InMemoryGradePublisher(),
        )

        # 3) Consumer receives passed=False -> FAILED, old active_bundle_id stays v1.
        fail_msg = GradingResultMessageDTO(
            schema_version=1,
            job_id=job_payload["job_id"],
            idempotency_key=f"bundle:{v2_id}",
            job_kind=JobKind.VERIFY_CHECKER.value,
            submission_id=None,
            grading_run_id=None,
            custom_run_id=None,
            bundle_id=v2_id,
            status=GradingStatus.GRADED.value,
            verdict=Verdict.CE.value,
            raw_score=None,
            max_time_ms=None,
            max_memory_kb=None,
            details=None,
            custom_run_result=None,
            checker_verification_result=CheckerVerificationResultPayloadDTO(
                passed=False,
                log="scorer.cpp:1: error: expected ';'",
            ),
            telemetry=TelemetryPayloadDTO(100, 110, 50, 0, 170, "worker-0", False),
        )
        assert processor.process_message(fail_msg).should_ack is True
        v2_row = TestcaseBundle.objects.get(id=v2_id)
        problem.refresh_from_db()
        assert v2_row.verification_status == BundleVerificationStatus.FAILED.value
        assert "expected ';'" in (v2_row.verification_log or "")
        assert problem.active_bundle_id == v1_id

        # 4) Consumer receives passed=True -> READY & active_bundle_id switches to v2.
        pass_msg = GradingResultMessageDTO(
            schema_version=1,
            job_id="job-vc-pass",
            idempotency_key=f"bundle:{v2_id}",
            job_kind=JobKind.VERIFY_CHECKER.value,
            submission_id=None,
            grading_run_id=None,
            custom_run_id=None,
            bundle_id=v2_id,
            status=GradingStatus.GRADED.value,
            verdict=Verdict.AC.value,
            raw_score=None,
            max_time_ms=None,
            max_memory_kb=None,
            details=None,
            custom_run_result=None,
            checker_verification_result=CheckerVerificationResultPayloadDTO(
                passed=True,
                log="Custom checker compiled and passed verification.",
            ),
            telemetry=TelemetryPayloadDTO(100, 110, 45, 0, 160, "worker-0", False),
        )
        assert processor.process_message(pass_msg).should_ack is True
        v2_row.refresh_from_db()
        problem.refresh_from_db()
        assert v2_row.verification_status == BundleVerificationStatus.READY.value
        assert problem.active_bundle_id == v2_id


@pytest.mark.django_db
def test_copy_from_problem_enforces_dual_course_staff_rbac_and_clones_bundle(
    tmp_path: Path,
) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        user_model = get_user_model()
        full_staff = user_model.objects.create_user(
            username="full_staff",
            password="pw",
            is_staff=True,
        )
        target_only_staff = user_model.objects.create_user(
            username="target_only",
            password="pw",
            is_staff=False,
        )
        source_course = "course-v1:Polban+CS101+2025"
        target_course = "course-v1:Polban+CS101+2026"
        target_only_staff.staff_course_ids = {target_course}  # type: ignore[attr-defined]

        source_problem = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+CS101+2025+type@reejudge+block@src1",
            course_id=source_course,
            slug="src1",
            scoring_style=ScoringStyle.ICPC.value,
            time_limit_ms=3500,
            memory_limit_kb=131072,
            starter_code={"CPP20": "int main() { return 0; }\n"},
            max_score=50.0,
        )
        source_bundle = TestcaseBundle.objects.create(
            problem=source_problem,
            sha256="a" * 64,
            storage_path="reejudge/bundles/1/aaa.zip",
            archive_size_bytes=1024,
            file_count=5,
            manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
            verification_status=BundleVerificationStatus.READY.value,
            uploaded_by_user_id=full_staff.id,
        )
        source_spec = source_problem.effective_grading_spec
        source_spec.active_bundle = source_bundle
        source_spec.save(update_fields=["active_bundle"])

        target_problem = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@dst1",
            course_id=target_course,
            slug="dst1",
        )
        copy_url = f"/api/reejudge/v1/admin/problems/{target_problem.id}/copy-from/"

        # 1) Staff on target ONLY (not source) -> 403 PERMISSION_DENIED.
        client_restricted = APIClient()
        client_restricted.force_authenticate(user=target_only_staff)
        forbidden = client_restricted.post(
            copy_url,
            {"source_problem_id": source_problem.id},
            format="json",
        )
        assert forbidden.status_code == 403
        assert forbidden.data["error"]["code"] == "PERMISSION_DENIED"

        # 2) Staff on both courses -> 200 OK, config & immutable bundle copied and activated.
        client_staff = APIClient()
        client_staff.force_authenticate(user=full_staff)
        ok = client_staff.post(
            copy_url,
            {"source_problem_id": source_problem.id},
            format="json",
        )
        assert ok.status_code == 200
        assert ok.data["config_copied"] is True
        assert ok.data["copied_bundle"]["sha256"] == source_bundle.sha256
        assert ok.data["copied_bundle"]["is_active"] is True

        target_problem.refresh_from_db()
        assert target_problem.scoring_style == ScoringStyle.ICPC.value
        assert target_problem.time_limit_ms == 3500
        assert target_problem.memory_limit_kb == 131072
        assert target_problem.starter_code == {"CPP20": "int main() { return 0; }\n"}
        assert target_problem.max_score == 50.0
        assert target_problem.active_bundle_id == ok.data["copied_bundle"]["id"]
        assert target_problem.active_bundle_id != source_bundle.id

        # 3) Copying from self -> 400 INVALID_PAYLOAD.
        self_copy = client_staff.post(
            copy_url,
            {"source_problem_id": target_problem.id},
            format="json",
        )
        assert self_copy.status_code == 400
        assert self_copy.data["error"]["code"] == "INVALID_PAYLOAD"


def test_zero_subprocess_or_shell_execution_in_host_package() -> None:
    src_root = REPO_ROOT / "src" / "reejudge"
    for py_file in sorted(src_root.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "subprocess", f"{py_file} imports subprocess"
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert not node.module.startswith("subprocess"), f"{py_file} imports subprocess"
