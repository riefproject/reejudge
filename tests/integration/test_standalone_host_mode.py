from __future__ import annotations

import io
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import (
    GradeSyncStatus,
    GradingStatus,
    JobKind,
    LanguageCode,
    ScoringStyle,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now, utc_now_ms
from reejudge.core.host_registry import reset_host_registry
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos import UploadBundleInputDTO
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.contests.interfaces import (
    get_subsection_sync_store,
    register_subsection_sync_store,
)
from reejudge.modules.grading.interfaces import (
    get_grade_publisher,
    register_grade_publisher,
)
from reejudge.modules.grading.models import GradingRun, UserProblemScore
from reejudge.modules.grading.processors import (
    EnqueueReconciler,
    GradeSyncReconciler,
    GradingResultProcessor,
    ResultConsumerLoop,
)
from reejudge.modules.grading.services import GradeSyncService
from reejudge.modules.problems.interfaces import (
    get_problem_directory_store,
    register_problem_directory_store,
)
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.dtos import SubmitCodeInputDTO
from reejudge.modules.submissions.services import SubmissionService


def _make_zip_bytes(cases: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in cases.items():
            zf.writestr(name, content)
    return buf.getvalue()


@pytest.mark.django_db
def test_standalone_host_mode_end_to_end(tmp_path: Path) -> None:
    orig_dir = get_problem_directory_store()
    orig_sub = get_subsection_sync_store()
    orig_pub = get_grade_publisher()

    reset_host_registry()
    register_problem_directory_store(None)
    register_subsection_sync_store(None)
    register_grade_publisher(None)

    try:
        scope_id = "community:open-round-1"
        user_model = get_user_model()
        staff = user_model.objects.create_user(
            username="comm_admin",
            password="pw",
            is_staff=True,
        )
        learner = user_model.objects.create_user(
            username="comm_learner",
            password="pw",
            first_name="Community",
            last_name="Coder",
        )

        # 1. Anonymous host capabilities check fails auth
        anon_client = APIClient()
        assert anon_client.get("/api/reejudge/v1/host/capabilities/").status_code in (401, 403)

        # 2. Authenticated host capabilities returns standalone defaults
        learner_client = APIClient()
        learner_client.force_authenticate(user=learner)
        caps_resp = learner_client.get("/api/reejudge/v1/host/capabilities/")
        assert caps_resp.status_code == 200
        assert caps_resp.data == {
            "host_name": "standalone",
            "supports_gradebook_sync": False,
            "supports_problem_directory_sync": False,
            "supports_subsection_sync": False,
            "supports_exam_focus_lock": False,
        }

        # 3. Staff creates bank problem + bundle + standalone problem placement
        staff_client = APIClient()
        staff_client.force_authenticate(user=staff)
        bank_resp = staff_client.post(
            "/api/reejudge/v1/admin/bank-problems/",
            {"slug": "comm-a-plus-b", "title": "Community A+B"},
            format="json",
        )
        assert bank_resp.status_code == 201
        bank_id = bank_resp.data["id"]

        problem = ProblemConfig.objects.create(
            usage_key="standalone:comm-a-plus-b",
            course_id=scope_id,
            slug="comm-a-plus-b",
            title="Community A+B",
            bank_problem_id=bank_id,
        )

        with override_settings(MEDIA_ROOT=str(tmp_path)):
            bundle_service = BundleService(storage=DjangoBundleStorageAdapter())
            bundle_service.upload_bundle(
                UploadBundleInputDTO(
                    problem_id=problem.id,
                    uploaded_by_user_id=staff.id,
                    archive_bytes=_make_zip_bytes({"p_1.in": b"1 2\n", "p_1.out": b"3\n"}),
                )
            )

        dir_resp = staff_client.get(f"/api/reejudge/v1/admin/courses/{scope_id}/problems/")
        assert dir_resp.status_code == 200
        assert dir_resp.data["total_count"] == 1

        sync_resp = staff_client.post(f"/api/reejudge/v1/admin/courses/{scope_id}/problems/sync/")
        assert sync_resp.status_code == 200
        assert sync_resp.data["synced_count"] == 0

        # 4. Learner submits and grading processor runs with grade_publisher=None
        broker = InMemoryStreamsBroker()
        submit_service = SubmissionService(broker=broker)
        outcome = submit_service.submit_code(
            SubmitCodeInputDTO(
                problem_id=problem.id,
                course_id=scope_id,
                user_id=learner.id,
                language=LanguageCode.PY312.value,
                source_code="a, b = map(int, input().split())\nprint(a + b)\n",
            )
        )

        _, _, job = broker.jobs.pop(0)
        now_ms = utc_now_ms()
        grade_sync_service = GradeSyncService(grade_publisher=None)
        processor = GradingResultProcessor(
            broker=broker,
            grade_publisher=None,
            grade_sync_service=grade_sync_service,
        )
        broker.push_result(
            {
                "schema_version": 1,
                "job_id": job["job_id"],
                "idempotency_key": f"{outcome.submission_id}:{outcome.grading_run_id}",
                "job_kind": JobKind.SUBMIT.value,
                "submission_id": outcome.submission_id,
                "grading_run_id": outcome.grading_run_id,
                "custom_run_id": None,
                "bundle_id": None,
                "status": GradingStatus.GRADED.value,
                "verdict": Verdict.AC.value,
                "raw_score": 100.0,
                "max_time_ms": 12,
                "max_memory_kb": 4096,
                "details": {
                    "compilation_output": "",
                    "test_data_results": [],
                    "subtask_results": [],
                },
                "custom_run_result": None,
                "checker_verification_result": None,
                "telemetry": {
                    "enqueued_at_ms": int(job["enqueued_at_ms"]),
                    "picked_up_at_ms": now_ms + 1,
                    "compile_ms": 0,
                    "execution_ms": 12,
                    "worker_finished_at_ms": now_ms + 15,
                    "worker_id": "standalone-worker-1",
                    "pch_used": False,
                },
            }
        )
        ResultConsumerLoop(
            stream_consumer=broker,
            result_processor=processor,
            enqueue_reconciler=EnqueueReconciler(broker=broker),
            grade_sync_reconciler=GradeSyncReconciler(grade_sync_service=grade_sync_service),
            consumer_id="standalone-1",
        ).run_once()

        score = UserProblemScore.objects.get(problem=problem, user_id=learner.id)
        assert score.effective_score == 100.0
        run = GradingRun.objects.get(id=outcome.grading_run_id)
        assert run.grade_sync_status == GradeSyncStatus.NA.value

        # 5. Standalone contest works end-to-end
        now = utc_now()
        contest_resp = staff_client.post(
            f"/api/reejudge/v1/admin/courses/{scope_id}/contests/",
            {
                "title": "Standalone Community Round",
                "style": ScoringStyle.ICPC.value,
                "start_time": (now - timedelta(minutes=10)).isoformat(),
                "end_time": (now + timedelta(hours=2)).isoformat(),
                "problems": [{"problem_id": problem.id, "alias": "A", "sort_order": 0}],
            },
            format="json",
        )
        assert contest_resp.status_code == 201
        contest_id = contest_resp.data["id"]

        board_resp = learner_client.get(
            f"/api/reejudge/v1/courses/{scope_id}/contests/{contest_id}/leaderboard/"
        )
        assert board_resp.status_code == 200
        assert len(board_resp.data["rows"]) == 1
        assert board_resp.data["rows"][0]["username"] == "comm_learner"
        assert board_resp.data["rows"][0]["participant_name"] == "Community Coder"

        # 6. Binding contest to external subsection fails cleanly with 501
        bound_resp = staff_client.post(
            f"/api/reejudge/v1/admin/courses/{scope_id}/contests/",
            {
                "title": "Bound Exam",
                "style": ScoringStyle.IOI.value,
                "start_time": (now - timedelta(minutes=10)).isoformat(),
                "end_time": (now + timedelta(hours=2)).isoformat(),
                "bound_subsection_usage_key": "block-v1:ORG+C+1+type@sequential+block@s1",
                "problems": [{"problem_id": problem.id, "alias": "A", "sort_order": 0}],
            },
            format="json",
        )
        assert bound_resp.status_code == 501
        assert bound_resp.data["error"]["code"] == "HOST_CAPABILITY_UNAVAILABLE"
    finally:
        reset_host_registry()
        register_problem_directory_store(orig_dir)
        register_subsection_sync_store(orig_sub)
        register_grade_publisher(orig_pub)
