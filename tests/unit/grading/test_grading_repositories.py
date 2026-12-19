from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import transaction

from reejudge.core.enums import GradeSyncStatus, GradingStatus, TriggerKind, Verdict
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.grading.dtos import (
    ScoreAggregationOutputDTO,
    TelemetryPayloadDTO,
)
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.grading.models.grading_telemetry_model import GradingTelemetry
from reejudge.modules.grading.repositories import (
    GradingRunRepository,
    GradingTelemetryRepository,
    UserProblemScoreRepository,
)
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.models.submission_model import Submission


def _create_problem_and_bundle() -> tuple[ProblemConfig, TestcaseBundle]:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@prob-g1",
        course_id="course-v1:Polban+CS101+2026",
        slug="prob-g1",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="a" * 64,
        storage_path="bundles/prob-g1/aaa.zip",
        archive_size_bytes=512,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    return problem, bundle


@pytest.mark.django_db
def test_telemetry_repository_is_idempotent_single_writer() -> None:
    problem, bundle = _create_problem_and_bundle()
    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=42,
        language="CPP20",
    )
    run = GradingRun.objects.create(
        job_id="job-tel-1",
        submission=sub,
        bundle=bundle,
        run_no=1,
    )

    repo = GradingTelemetryRepository()
    first = repo.upsert_for_run(
        grading_run_id=run.id,
        telemetry=TelemetryPayloadDTO(
            enqueued_at_ms=1000,
            picked_up_at_ms=1050,
            compile_ms=200,
            execution_ms=90,
            worker_finished_at_ms=1350,
            worker_id="worker-a",
            pch_used=True,
        ),
        persisted_at_ms=1380,
    )
    second = repo.upsert_for_run(
        grading_run_id=run.id,
        telemetry=TelemetryPayloadDTO(
            enqueued_at_ms=1000,
            picked_up_at_ms=1050,
            compile_ms=180,
            execution_ms=85,
            worker_finished_at_ms=1340,
            worker_id="worker-b",
            pch_used=False,
        ),
        persisted_at_ms=1390,
    )

    assert GradingTelemetry.objects.filter(grading_run_id=run.id).count() == 1
    assert first.worker_id == "worker-a"
    assert second.worker_id == "worker-b"
    assert second.persisted_at_ms == 1390
    loaded = repo.get_by_run_id(run.id)
    assert loaded == second


@pytest.mark.django_db
def test_reconciler_queries_filter_stale_pending_enqueue_and_grade_sync() -> None:
    problem, bundle = _create_problem_and_bundle()
    now = utc_now()
    old_time = now - timedelta(seconds=120)
    fresh_time = now - timedelta(seconds=5)

    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=10,
        language="PY312",
    )
    stale_enqueue = GradingRun.objects.create(
        job_id="job-stale-enq",
        submission=sub,
        bundle=bundle,
        run_no=1,
        status=GradingStatus.PENDING_ENQUEUE.value,
        created_at=old_time,
    )
    GradingRun.objects.create(
        job_id="job-fresh-enq",
        submission=sub,
        bundle=bundle,
        run_no=2,
        status=GradingStatus.PENDING_ENQUEUE.value,
        created_at=fresh_time,
    )
    stale_failed_sync = GradingRun.objects.create(
        job_id="job-failed-sync",
        submission=sub,
        bundle=bundle,
        run_no=3,
        status=GradingStatus.GRADED.value,
        grade_sync_status=GradeSyncStatus.FAILED.value,
        created_at=old_time,
    )
    stale_pending_sync = GradingRun.objects.create(
        job_id="job-pending-sync",
        submission=sub,
        bundle=bundle,
        run_no=4,
        status=GradingStatus.GRADED.value,
        grade_sync_status=GradeSyncStatus.PENDING.value,
        created_at=old_time + timedelta(seconds=1),
    )
    GradingRun.objects.create(
        job_id="job-already-synced",
        submission=sub,
        bundle=bundle,
        run_no=5,
        status=GradingStatus.GRADED.value,
        grade_sync_status=GradeSyncStatus.SYNCED.value,
        created_at=old_time,
    )

    repo = GradingRunRepository()
    cutoff = now - timedelta(seconds=60)

    enq_candidates = repo.find_stale_pending_enqueue(cutoff)
    assert [r.id for r in enq_candidates] == [stale_enqueue.id]

    sync_candidates = repo.find_pending_or_failed_grade_sync(cutoff)
    assert [r.id for r in sync_candidates] == [stale_failed_sync.id, stale_pending_sync.id]


@pytest.mark.django_db
def test_persist_grading_result_guards_latest_run_order_and_official_listing() -> None:
    problem, bundle = _create_problem_and_bundle()
    now = utc_now()

    sub_official = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=7,
        language="CPP20",
        submitted_at=now - timedelta(minutes=2),
    )
    run_v1 = GradingRun.objects.create(
        job_id="job-v1",
        submission=sub_official,
        bundle=bundle,
        run_no=1,
    )
    run_v2 = GradingRun.objects.create(
        job_id="job-v2",
        submission=sub_official,
        bundle=bundle,
        run_no=2,
        trigger_kind=TriggerKind.REJUDGE.value,
    )
    sub_official.latest_grading_run = run_v2
    sub_official.save(update_fields=["latest_grading_run"])

    sub_late = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=7,
        language="CPP20",
        is_late=True,
        submitted_at=now - timedelta(minutes=1),
    )
    run_late = GradingRun.objects.create(
        job_id="job-late",
        submission=sub_late,
        bundle=bundle,
        run_no=1,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    sub_late.latest_grading_run = run_late
    sub_late.save(update_fields=["latest_grading_run"])

    repo = GradingRunRepository()
    with transaction.atomic():
        repo.persist_grading_result(
            run_id=run_v1.id,
            status=GradingStatus.GRADED.value,
            verdict=Verdict.WA.value,
            raw_score=20.0,
            max_time_ms=10,
            max_memory_kb=1024,
            details_json={"compilation_output": ""},
            grade_sync_status=GradeSyncStatus.NA.value,
            graded_at=now,
        )

    sub_official.refresh_from_db()
    assert sub_official.latest_grading_run_id == run_v2.id

    with transaction.atomic():
        repo.persist_grading_result(
            run_id=run_v2.id,
            status=GradingStatus.GRADED.value,
            verdict=Verdict.AC.value,
            raw_score=100.0,
            max_time_ms=25,
            max_memory_kb=2048,
            details_json={"compilation_output": ""},
            grade_sync_status=GradeSyncStatus.PENDING.value,
            graded_at=now,
        )

    official_runs = repo.list_official_latest_runs(problem.id, 7)
    assert len(official_runs) == 1
    assert official_runs[0].grading_run_id == run_v2.id
    assert official_runs[0].raw_score == 100.0

    score_repo = UserProblemScoreRepository()
    with transaction.atomic():
        locked = score_repo.lock_or_create(problem.id, 7, max_score=100.0)
        assert locked.effective_score == 0.0
        updated = score_repo.apply_aggregation(
            problem_id=problem.id,
            user_id=7,
            aggregation=ScoreAggregationOutputDTO(
                effective_submission_id=sub_official.id,
                effective_grading_run_id=run_v2.id,
                effective_verdict=Verdict.AC.value,
                effective_score=100.0,
                max_score=100.0,
                official_attempt_count=1,
                icpc_wrong_before_ac=0,
                first_ac_at=sub_official.submitted_at,
                last_affecting_at=sub_official.submitted_at,
                is_completion_satisfied=True,
            ),
        )
    assert updated.effective_score == 100.0
    assert updated.completion_emitted is False

    score_repo.mark_completion_emitted(problem.id, 7)
    reloaded = score_repo.get_for_problem_and_user(problem.id, 7)
    assert reloaded is not None
    assert reloaded.completion_emitted is True
