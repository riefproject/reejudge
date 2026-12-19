from __future__ import annotations

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import (
    GradeSyncStatus,
    GradingStatus,
    JobKind,
    JobPriority,
    TriggerKind,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.management.commands.reejudge_consume_results import Command as ConsumeCommand
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.grading.interfaces import InMemoryGradePublisher
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.grading.models.user_problem_score_model import UserProblemScore
from reejudge.modules.grading.processors import (
    EnqueueReconciler,
    GradeSyncReconciler,
    ResultConsumerLoop,
)
from reejudge.modules.grading.services import GradeSyncService
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.models.custom_run_model import CustomRun
from reejudge.modules.submissions.models.submission_model import Submission
from reejudge.modules.submissions.models.submission_source_model import SubmissionSource


def _create_problem_and_bundle(slug: str = "rec-p1") -> tuple[ProblemConfig, TestcaseBundle]:
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:Polban+CS101+2026+type@reejudge+block@{slug}",
        course_id="course-v1:Polban+CS101+2026",
        slug=slug,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="d" * 64,
        storage_path=f"bundles/{slug}/ddd.zip",
        archive_size_bytes=256,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    return problem, bundle


def _create_pending_grading_run(
    problem: ProblemConfig,
    bundle: TestcaseBundle,
    *,
    job_id: str,
    created_at_offset_secs: int,
    user_id: int = 42,
    trigger_kind: str = TriggerKind.INITIAL.value,
) -> tuple[Submission, GradingRun]:
    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=user_id,
        language="CPP20",
    )
    SubmissionSource.objects.create(
        submission=sub,
        source_code="int main(){return 0;}",
        source_size_bytes=21,
        source_sha256="e" * 64,
    )
    run = GradingRun.objects.create(
        job_id=job_id,
        submission=sub,
        bundle=bundle,
        run_no=1,
        trigger_kind=trigger_kind,
        priority=JobPriority.NORMAL.value,
        status=GradingStatus.PENDING_ENQUEUE.value,
        created_at=utc_now() - timedelta(seconds=created_at_offset_secs),
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])
    return sub, run


@pytest.mark.django_db
def test_enqueue_reconciler_recovers_grading_run_and_custom_run_on_retry() -> None:
    problem, bundle = _create_problem_and_bundle("rec-ok")
    _, run = _create_pending_grading_run(
        problem, bundle, job_id="job-rec-sub", created_at_offset_secs=25
    )
    custom = CustomRun.objects.create(
        job_id="job-rec-custom",
        problem=problem,
        user_id=77,
        language="PY312",
        source_code="print(1)",
        custom_input="",
        status=GradingStatus.PENDING_ENQUEUE.value,
        created_at=utc_now() - timedelta(seconds=20),
    )

    broker = InMemoryStreamsBroker()
    broker.fail_enqueue_remaining = 2  # First sweep fails both; second sweep succeeds!
    reconciler = EnqueueReconciler(broker=broker)

    first = reconciler.run_once()
    assert first.requeued_count == 0
    assert first.failed_count == 0

    second = reconciler.run_once()
    assert second.requeued_count == 2
    assert second.failed_count == 0

    run.refresh_from_db()
    custom.refresh_from_db()
    assert run.status == GradingStatus.QUEUED.value
    assert run.broker_msg_id is not None
    assert custom.status == GradingStatus.QUEUED.value
    assert custom.broker_msg_id is not None
    assert {payload["job_id"] for _, _, payload in broker.jobs} == {
        "job-rec-sub",
        "job-rec-custom",
    }


@pytest.mark.django_db
def test_enqueue_reconciler_marks_system_error_after_3_retries_or_60s_age() -> None:
    problem, bundle = _create_problem_and_bundle("rec-fail")
    _, run_retry = _create_pending_grading_run(
        problem, bundle, job_id="job-retry-3x", created_at_offset_secs=20, user_id=11
    )
    _, run_expired = _create_pending_grading_run(
        problem, bundle, job_id="job-age-65s", created_at_offset_secs=65, user_id=12
    )
    _, run_rejudge_expired = _create_pending_grading_run(
        problem,
        bundle,
        job_id="job-rejudge-65s",
        created_at_offset_secs=65,
        user_id=13,
        trigger_kind=TriggerKind.REJUDGE.value,
    )
    custom_retry = CustomRun.objects.create(
        job_id="job-custom-3x",
        problem=problem,
        user_id=14,
        language="PY312",
        source_code="print(1)",
        custom_input="",
        status=GradingStatus.PENDING_ENQUEUE.value,
        created_at=utc_now() - timedelta(seconds=20),
    )

    broker = InMemoryStreamsBroker()
    broker.fail_enqueue_remaining = 100
    reconciler = EnqueueReconciler(broker=broker)

    s1 = reconciler.run_once()
    assert s1.failed_count == 2  # The two >60s runs fail immediately.
    s2 = reconciler.run_once()
    assert s2.failed_count == 0
    s3 = reconciler.run_once()
    assert s3.failed_count == 2  # Both retryable runs hit 3/3 retries and fail.

    run_retry.refresh_from_db()
    run_expired.refresh_from_db()
    run_rejudge_expired.refresh_from_db()
    custom_retry.refresh_from_db()

    assert run_retry.status == GradingStatus.SYSTEM_ERROR.value
    assert run_expired.status == GradingStatus.SYSTEM_ERROR.value
    assert run_rejudge_expired.status == GradingStatus.SYSTEM_ERROR.value
    assert custom_retry.status == GradingStatus.SYSTEM_ERROR.value

    assert (11, "job-retry-3x") in broker.released_slots
    assert (12, "job-age-65s") in broker.released_slots
    assert (14, "job-custom-3x") in broker.released_slots
    assert (13, "job-rejudge-65s") not in broker.released_slots


@pytest.mark.django_db
def test_grade_sync_reconciler_retries_failed_and_pending_runs() -> None:
    problem, bundle = _create_problem_and_bundle("sync-rec")
    sub, run = _create_pending_grading_run(
        problem, bundle, job_id="job-sync-fail", created_at_offset_secs=30
    )
    run.status = GradingStatus.GRADED.value
    run.verdict = Verdict.AC.value
    run.raw_score = 100.0
    run.grade_sync_status = GradeSyncStatus.FAILED.value
    run.save()

    UserProblemScore.objects.create(
        problem=problem,
        user_id=sub.user_id,
        effective_submission=sub,
        effective_grading_run=run,
        effective_score=100.0,
        max_score=100.0,
        official_attempt_count=1,
        completion_emitted=False,
    )

    publisher = InMemoryGradePublisher()
    sync_service = GradeSyncService(grade_publisher=publisher)
    reconciler = GradeSyncReconciler(grade_sync_service=sync_service)

    stats = reconciler.run_once()
    assert stats.synced_count == 1
    assert stats.failed_count == 0

    run.refresh_from_db()
    assert run.grade_sync_status == GradeSyncStatus.SYNCED.value
    assert len(publisher.published_scores) == 1
    assert publisher.published_scores[0].raw_earned == 100.0
    assert len(publisher.emitted_completions) == 1


@pytest.mark.django_db(transaction=True)
def test_consume_results_management_command_once_mode_is_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    problem, bundle = _create_problem_and_bundle("cmd-once")
    sub, run = _create_pending_grading_run(
        problem, bundle, job_id="job-cmd-1", created_at_offset_secs=2
    )
    run.status = GradingStatus.QUEUED.value
    run.save(update_fields=["status"])

    broker = InMemoryStreamsBroker()
    broker.push_result(
        {
            "schema_version": 1,
            "job_id": "job-cmd-1",
            "idempotency_key": f"{sub.id}:{run.id}",
            "job_kind": JobKind.SUBMIT.value,
            "submission_id": sub.id,
            "grading_run_id": run.id,
            "custom_run_id": None,
            "bundle_id": None,
            "status": GradingStatus.GRADED.value,
            "verdict": Verdict.AC.value,
            "raw_score": 100.0,
            "max_time_ms": 20,
            "max_memory_kb": 2048,
            "details": {"compilation_output": "", "test_data_results": [], "subtask_results": []},
            "custom_run_result": None,
            "checker_verification_result": None,
            "telemetry": {
                "enqueued_at_ms": 1000,
                "picked_up_at_ms": 1010,
                "compile_ms": 80,
                "execution_ms": 20,
                "worker_finished_at_ms": 1120,
                "worker_id": "worker-cmd",
                "pch_used": True,
            },
        },
        msg_id="1766078400-0",
    )
    publisher = InMemoryGradePublisher()

    original_builder = ConsumeCommand.build_consumer_loop

    def _patched_builder(
        self: ConsumeCommand,
        *,
        consumer_id: str,
        reconcile_interval_sec: int,
        reclaim_min_idle_ms: int,
        block_ms: int,
    ) -> ResultConsumerLoop:
        return original_builder(
            self,
            consumer_id=consumer_id,
            reconcile_interval_sec=reconcile_interval_sec,
            reclaim_min_idle_ms=reclaim_min_idle_ms,
            block_ms=block_ms,
            broker=broker,
            stream_consumer=broker,
            grade_publisher=publisher,
        )

    monkeypatch.setattr(ConsumeCommand, "build_consumer_loop", _patched_builder)

    out = StringIO()
    call_command("reejudge_consume_results", "--once", "--consumer-id=ci-test", stdout=out)

    assert "Processed 1 result message(s)" in out.getvalue()
    assert broker.ensured_group is True
    assert broker.acked_ids == ["1766078400-0"]
    run.refresh_from_db()
    assert run.status == GradingStatus.GRADED.value
    assert run.grade_sync_status == GradeSyncStatus.SYNCED.value
    assert len(publisher.published_scores) == 1
