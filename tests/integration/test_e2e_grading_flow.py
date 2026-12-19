from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.test import override_settings
from tests.fakes import InMemoryStreamsBroker, TransactionAssertingGradePublisher

from reejudge.core.enums import (
    GradeSyncStatus,
    GradingPolicy,
    GradingStatus,
    JobKind,
    LanguageCode,
    ScoringStyle,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now, utc_now_ms
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos import UploadBundleInputDTO
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.grading.interfaces import InMemoryGradePublisher
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.grading.models.grading_telemetry_model import GradingTelemetry
from reejudge.modules.grading.models.user_problem_score_model import UserProblemScore
from reejudge.modules.grading.processors import (
    EnqueueReconciler,
    GradeSyncReconciler,
    GradingResultProcessor,
    ResultConsumerLoop,
)
from reejudge.modules.grading.repositories import GradingRunRepository
from reejudge.modules.grading.services import GradeSyncService
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.dtos import SubmitCodeInputDTO
from reejudge.modules.submissions.models.submission_model import Submission
from reejudge.modules.submissions.services import (
    RejudgeService,
    StatusPollingService,
    SubmissionService,
)


def _make_judgels_zip(cases: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in cases.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _execute_python_job_against_bundle(
    job_payload: dict[str, Any],
    bundle_zip_bytes: bytes,
) -> dict[str, Any]:
    """Evaluate a PY312 SUBMIT job against a Judgels bundle ZIP, mirroring worker output."""
    picked_up = max(utc_now_ms(), int(job_payload["enqueued_at_ms"]) + 5)
    t0 = utc_now_ms()
    passed = 0
    total = 0
    verdict = Verdict.AC.value

    with zipfile.ZipFile(io.BytesIO(bundle_zip_bytes), "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        for group in manifest["test_groups"]:
            if int(group["id"]) == 0:
                continue
            for tc in group["test_cases"]:
                total += 1
                stdin_data = zf.read(tc["input"]).decode("utf-8")
                expected = zf.read(tc["output"]).decode("utf-8").strip()
                proc = subprocess.run(
                    [sys.executable, "-c", job_payload["source_code"]],
                    input=stdin_data,
                    text=True,
                    capture_output=True,
                    timeout=3,
                    check=False,
                )
                if proc.returncode != 0:
                    verdict = Verdict.RTE.value
                elif proc.stdout.strip() == expected:
                    passed += 1
                elif verdict == Verdict.AC.value:
                    verdict = Verdict.WA.value

    exec_ms = max(1, utc_now_ms() - t0)
    finished = max(utc_now_ms(), picked_up + exec_ms + 2)
    max_score = float(job_payload["scoring"]["max_score"])
    raw_score = round((passed / total) * max_score, 6) if total > 0 else 0.0
    if passed == total and total > 0:
        verdict = Verdict.AC.value
    elif passed > 0 and verdict == Verdict.WA.value:
        verdict = Verdict.OK.value

    return {
        "schema_version": 1,
        "job_id": job_payload["job_id"],
        "idempotency_key": f"{job_payload['submission_id']}:{job_payload['grading_run_id']}",
        "job_kind": JobKind.SUBMIT.value,
        "submission_id": job_payload["submission_id"],
        "grading_run_id": job_payload["grading_run_id"],
        "custom_run_id": None,
        "bundle_id": None,
        "status": GradingStatus.GRADED.value,
        "verdict": verdict,
        "raw_score": raw_score,
        "max_time_ms": exec_ms,
        "max_memory_kb": 4096,
        "details": {"compilation_output": "", "test_data_results": [], "subtask_results": []},
        "custom_run_result": None,
        "checker_verification_result": None,
        "telemetry": {
            "enqueued_at_ms": int(job_payload["enqueued_at_ms"]),
            "picked_up_at_ms": picked_up,
            "compile_ms": 0,
            "execution_ms": exec_ms,
            "worker_finished_at_ms": finished,
            "worker_id": "e2e-worker-0",
            "pch_used": False,
        },
    }


def _build_consumer_loop(
    broker: InMemoryStreamsBroker,
    publisher: InMemoryGradePublisher,
) -> ResultConsumerLoop:
    grade_sync = GradeSyncService(grade_publisher=publisher)
    processor = GradingResultProcessor(
        broker=broker,
        grade_publisher=publisher,
        grade_sync_service=grade_sync,
    )
    return ResultConsumerLoop(
        stream_consumer=broker,
        result_processor=processor,
        enqueue_reconciler=EnqueueReconciler(broker=broker),
        grade_sync_reconciler=GradeSyncReconciler(grade_sync_service=grade_sync),
        consumer_id="e2e-consumer-0",
    )


@pytest.mark.integration
@pytest.mark.django_db(transaction=True)
def test_e2e_upload_submit_worker_consumer_telemetry_and_grade_sync(
    tmp_path: Path,
) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _run_e2e_upload_submit_flow()


def _run_e2e_upload_submit_flow() -> None:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@e2e-1",
        course_id="course-v1:Polban+CS101+2026",
        slug="e2e-1",
        scoring_style=ScoringStyle.IOI.value,
        grading_policy=GradingPolicy.BEST_SCORE.value,
    )

    storage = DjangoBundleStorageAdapter()
    bundle_service = BundleService(storage=storage)
    raw_zip = _make_judgels_zip(
        {
            "e2e_1.in": b"5\n",
            "e2e_1.out": b"10\n",
            "e2e_2.in": b"7\n",
            "e2e_2.out": b"14\n",
        }
    )
    upload_out = bundle_service.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=1,
            archive_bytes=raw_zip,
        )
    )
    stored_bytes = storage.open_bundle(upload_out.storage_path).read()

    broker = InMemoryStreamsBroker()
    publisher = TransactionAssertingGradePublisher()
    submit_service = SubmissionService(broker=broker)
    polling_service = StatusPollingService(broker=broker)

    submit_out = submit_service.submit_code(
        SubmitCodeInputDTO(
            problem_id=problem.id,
            course_id=problem.course_id,
            user_id=42,
            language=LanguageCode.PY312.value,
            source_code="print(int(input()) * 2)\n",
        )
    )
    assert submit_out.status == GradingStatus.QUEUED.value
    assert len(broker.jobs) == 1

    _, _, job_payload = broker.jobs.pop(0)
    broker.status_cache[job_payload["job_id"]] = "RUNNING"
    result_payload = _execute_python_job_against_bundle(job_payload, stored_bytes)
    broker.push_result(result_payload)

    loop = _build_consumer_loop(broker, publisher)
    assert loop.run_once() == 1

    status_dto = polling_service.get_submission_status(
        submission_id=submit_out.submission_id,
        actor_user_id=42,
        is_staff=False,
    )
    assert status_dto.status == GradingStatus.GRADED.value
    assert status_dto.verdict == Verdict.AC.value
    assert status_dto.raw_score == 100.0

    # Verify all 4 telemetry metrics are persisted cleanly.
    tel = GradingTelemetry.objects.get(grading_run_id=submit_out.grading_run_id)
    assert tel.picked_up_at_ms >= tel.enqueued_at_ms
    assert tel.execution_ms >= 1
    assert tel.worker_finished_at_ms >= tel.picked_up_at_ms
    assert tel.persisted_at_ms >= tel.worker_finished_at_ms

    # Verify Phase 2 ran outside transaction.atomic(), emitted SCORE_PUBLISHED & Completion.
    assert publisher.in_atomic_flags == [False, False]
    assert len(publisher.published_scores) == 1
    assert publisher.published_scores[0].raw_earned == 100.0
    assert publisher.published_scores[0].only_if_higher is False
    assert publisher.emitted_completions == [(42, problem.course_id, problem.usage_key)]
    assert broker.pending[42] == set()
    assert broker.get_running_status(job_payload["job_id"]) is None


@pytest.mark.integration
@pytest.mark.django_db(transaction=True)
def test_e2e_out_of_order_last_submission_and_fast_worker_race(
    tmp_path: Path,
) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _run_e2e_out_of_order_and_race_flow()


def _run_e2e_out_of_order_and_race_flow() -> None:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@e2e-ooo",
        course_id="course-v1:Polban+CS101+2026",
        slug="e2e-ooo",
        grading_policy=GradingPolicy.LAST_SUBMISSION.value,
    )
    storage = DjangoBundleStorageAdapter()
    bundle_out = BundleService(storage=storage).upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=1,
            archive_bytes=_make_judgels_zip(
                {"p_1.in": b"2\n", "p_1.out": b"4\n", "p_2.in": b"3\n", "p_2.out": b"6\n"}
            ),
        )
    )
    stored_bytes = storage.open_bundle(bundle_out.storage_path).read()

    broker = InMemoryStreamsBroker()
    publisher = InMemoryGradePublisher()
    submit_service = SubmissionService(broker=broker)

    s1 = submit_service.submit_code(
        SubmitCodeInputDTO(
            problem_id=problem.id,
            course_id=problem.course_id,
            user_id=42,
            language=LanguageCode.PY312.value,
            source_code="print(int(input()) * 2)\n",
        )
    )
    s2 = submit_service.submit_code(
        SubmitCodeInputDTO(
            problem_id=problem.id,
            course_id=problem.course_id,
            user_id=42,
            language=LanguageCode.PY312.value,
            source_code="print(4)\n",
        )
    )
    Submission.objects.filter(id=s1.submission_id).update(
        submitted_at=utc_now() - timedelta(seconds=60)
    )
    Submission.objects.filter(id=s2.submission_id).update(
        submitted_at=utc_now() - timedelta(seconds=10)
    )

    # Simulate fast-worker race on s2: run is still PENDING_ENQUEUE when consumer finishes it.
    GradingRun.objects.filter(id=s2.grading_run_id).update(
        status=GradingStatus.PENDING_ENQUEUE.value
    )

    _, _, job1 = broker.jobs[0]
    _, _, job2 = broker.jobs[1]

    # Worker finishes s2 (50.0) first, then s1 (100.0) later.
    broker.push_result(_execute_python_job_against_bundle(job2, stored_bytes))
    loop = _build_consumer_loop(broker, publisher)
    loop.run_once()

    # Delayed host guarded update must NOT revert GRADED back to QUEUED.
    reverted = GradingRunRepository().mark_queued_if_pending(s2.grading_run_id, "late-msg-id")
    assert reverted == 0
    assert GradingRun.objects.get(id=s2.grading_run_id).status == GradingStatus.GRADED.value

    # Now s1 finishes with 100.0; LAST_SUBMISSION must keep s2's 50.0!
    broker.push_result(_execute_python_job_against_bundle(job1, stored_bytes))
    loop.run_once()

    score = UserProblemScore.objects.get(problem=problem, user_id=42)
    assert score.effective_submission_id == s2.submission_id
    assert score.effective_score == 50.0
    assert [p.raw_earned for p in publisher.published_scores] == [50.0]


@pytest.mark.integration
@pytest.mark.django_db(transaction=True)
def test_e2e_rejudge_lowers_score_and_phase2_transient_error_recovers(
    tmp_path: Path,
) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _run_e2e_rejudge_and_phase2_retry_flow()


def _run_e2e_rejudge_and_phase2_retry_flow() -> None:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@e2e-rej",
        course_id="course-v1:Polban+CS101+2026",
        slug="e2e-rej",
    )
    storage = DjangoBundleStorageAdapter()
    bundle_service = BundleService(storage=storage)

    # Bundle v1: single TC where hardcoding "4" passes 100%.
    b1 = bundle_service.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=1,
            archive_bytes=_make_judgels_zip({"p_1.in": b"2\n", "p_1.out": b"4\n"}),
        )
    )
    b1_bytes = storage.open_bundle(b1.storage_path).read()

    broker = InMemoryStreamsBroker()
    publisher = InMemoryGradePublisher()
    submit_service = SubmissionService(broker=broker)
    rejudge_service = RejudgeService(broker=broker)
    loop = _build_consumer_loop(broker, publisher)

    s1 = submit_service.submit_code(
        SubmitCodeInputDTO(
            problem_id=problem.id,
            course_id=problem.course_id,
            user_id=42,
            language=LanguageCode.PY312.value,
            source_code="print(4)\n",
        )
    )
    _, _, job_v1 = broker.jobs.pop(0)
    broker.push_result(_execute_python_job_against_bundle(job_v1, b1_bytes))
    loop.run_once()
    assert publisher.published_scores[-1].raw_earned == 100.0

    # Bundle v2 adds a second TC so hardcoded "4" drops to 50.0 upon rejudge.
    b2 = bundle_service.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=1,
            archive_bytes=_make_judgels_zip(
                {"p_1.in": b"2\n", "p_1.out": b"4\n", "p_2.in": b"3\n", "p_2.out": b"6\n"}
            ),
        )
    )
    b2_bytes = storage.open_bundle(b2.storage_path).read()

    rejudge_out = rejudge_service.rejudge_problem(problem.id)
    assert rejudge_out.total_rejudged == 1
    rejudge_run_id = rejudge_out.grading_run_ids[0]
    _, _, job_v2 = broker.jobs.pop(0)

    # Inject a transient Phase 2 failure on the rejudge sync.
    publisher.fail_next_publish_count = 1
    broker.push_result(_execute_python_job_against_bundle(job_v2, b2_bytes))
    loop.run_once()

    run_v2 = GradingRun.objects.get(id=rejudge_run_id)
    assert run_v2.status == GradingStatus.GRADED.value
    assert run_v2.grade_sync_status == GradeSyncStatus.FAILED.value
    assert len(broker.unacked_results) == 1

    # Second loop iteration reclaims the unacked message and completes Phase 2 idempotently.
    loop.run_once()
    run_v2.refresh_from_db()
    assert run_v2.grade_sync_status == GradeSyncStatus.SYNCED.value
    assert len(broker.unacked_results) == 0
    assert publisher.published_scores[-1].raw_earned == 50.0
    assert publisher.published_scores[-1].only_if_higher is False
    assert GradingTelemetry.objects.filter(grading_run_id=rejudge_run_id).count() == 1
    assert s1.submission_id == run_v2.submission_id
