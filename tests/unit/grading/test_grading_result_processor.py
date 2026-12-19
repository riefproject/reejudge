from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.db import connection

from reejudge.core.constants import DEFAULT_PENDING_SLOT_TTL_SECONDS
from reejudge.core.enums import (
    BundleVerificationStatus,
    GradeSyncStatus,
    GradingPolicy,
    GradingStatus,
    JobKind,
    JobPriority,
    ScoringStyle,
    TriggerKind,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.grading.dtos import (
    CheckerVerificationResultPayloadDTO,
    CustomRunResultPayloadDTO,
    GradePublishPayloadDTO,
    GradingResultMessageDTO,
    TelemetryPayloadDTO,
)
from reejudge.modules.grading.interfaces import InMemoryGradePublisher
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.grading.models.grading_telemetry_model import GradingTelemetry
from reejudge.modules.grading.models.user_problem_score_model import UserProblemScore
from reejudge.modules.grading.processors import GradingResultProcessor
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.models.custom_run_model import CustomRun
from reejudge.modules.submissions.models.submission_model import Submission


class FakeBroker:
    def __init__(self) -> None:
        self.released_slots: list[tuple[int, str]] = []
        self.cleared_status_keys: list[str] = []
        self.invalidated_contests: list[int] = []

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = DEFAULT_PENDING_SLOT_TTL_SECONDS,
    ) -> bool:
        del user_id, job_id, now_sec, max_pending, ttl_sec
        return True

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        self.released_slots.append((user_id, job_id))

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        del priority, payload
        return "1-0"

    def get_running_status(self, job_id: str) -> str | None:
        del job_id
        return None

    def clear_running_status(self, job_id: str) -> None:
        self.cleared_status_keys.append(job_id)

    def invalidate_scoreboard(self, contest_id: int) -> None:
        self.invalidated_contests.append(contest_id)


class StaticContestLookup:
    def __init__(self, contest_ids: list[int]) -> None:
        self._contest_ids = contest_ids

    def list_contest_ids_for_problem(self, problem_id: int) -> list[int]:
        del problem_id
        return list(self._contest_ids)


class TransactionAssertingPublisher(InMemoryGradePublisher):
    def __init__(self) -> None:
        super().__init__()
        self.in_atomic_flags: list[bool] = []

    def publish_score(self, payload: GradePublishPayloadDTO) -> None:
        self.in_atomic_flags.append(bool(connection.in_atomic_block))
        super().publish_score(payload)

    def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None:
        self.in_atomic_flags.append(bool(connection.in_atomic_block))
        super().emit_completion(user_id, course_id, usage_key)


def _create_problem_and_bundle(
    *,
    slug: str = "prob-p1",
    grading_policy: str = GradingPolicy.BEST_SCORE.value,
    scoring_style: str = ScoringStyle.IOI.value,
    completion_threshold: float = 0.60,
) -> tuple[ProblemConfig, TestcaseBundle]:
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:Polban+CS101+2026+type@reejudge+block@{slug}",
        course_id="course-v1:Polban+CS101+2026",
        slug=slug,
        grading_policy=grading_policy,
        scoring_style=scoring_style,
        completion_threshold=completion_threshold,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="b" * 64,
        storage_path=f"bundles/{slug}/bbb.zip",
        archive_size_bytes=256,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    problem.active_bundle = bundle
    problem.save(update_fields=["active_bundle"])
    return problem, bundle


def _create_submission_and_run(
    problem: ProblemConfig,
    bundle: TestcaseBundle,
    *,
    user_id: int = 42,
    job_id: str = "job-1",
    run_no: int = 1,
    trigger_kind: str = TriggerKind.INITIAL.value,
    is_late: bool = False,
    is_staff_submission: bool = False,
    submitted_at_offset_secs: int = 0,
) -> tuple[Submission, GradingRun]:
    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=user_id,
        language="CPP20",
        is_late=is_late,
        is_staff_submission=is_staff_submission,
        submitted_at=utc_now() + timedelta(seconds=submitted_at_offset_secs),
    )
    run = GradingRun.objects.create(
        job_id=job_id,
        submission=sub,
        bundle=bundle,
        run_no=run_no,
        trigger_kind=trigger_kind,
        status=GradingStatus.QUEUED.value,
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])
    return sub, run


def _make_submit_msg(
    sub: Submission,
    run: GradingRun,
    *,
    status: str = GradingStatus.GRADED.value,
    verdict: str | None = Verdict.AC.value,
    raw_score: float | None = 100.0,
) -> GradingResultMessageDTO:
    return GradingResultMessageDTO(
        schema_version=1,
        job_id=run.job_id,
        idempotency_key=f"{sub.id}:{run.id}",
        job_kind=JobKind.SUBMIT.value,
        submission_id=sub.id,
        grading_run_id=run.id,
        custom_run_id=None,
        bundle_id=None,
        status=status,
        verdict=verdict,
        raw_score=raw_score,
        max_time_ms=35,
        max_memory_kb=4096,
        details={"compilation_output": "", "test_data_results": [], "subtask_results": []},
        custom_run_result=None,
        checker_verification_result=None,
        telemetry=TelemetryPayloadDTO(
            enqueued_at_ms=1000,
            picked_up_at_ms=1020,
            compile_ms=120,
            execution_ms=35,
            worker_finished_at_ms=1180,
            worker_id="worker-0",
            pch_used=True,
        ),
    )


@pytest.mark.django_db(transaction=True)
def test_submit_happy_path_runs_phase2_outside_atomic_transaction() -> None:
    problem, bundle = _create_problem_and_bundle(slug="happy-1")
    sub, run = _create_submission_and_run(problem, bundle, job_id="job-happy")
    broker = FakeBroker()
    publisher = TransactionAssertingPublisher()
    processor = GradingResultProcessor(
        broker=broker,
        grade_publisher=publisher,
        contest_lookup=StaticContestLookup([77]),
    )

    res = processor.process_message(
        _make_submit_msg(sub, run, verdict=Verdict.AC.value, raw_score=100.0)
    )

    assert res.should_ack is True
    assert res.grade_synced is True
    assert res.was_duplicate is False

    # Critical DoD assertion: both publish_score and emit_completion ran outside DB transaction.
    assert publisher.in_atomic_flags == [False, False]
    assert len(publisher.published_scores) == 1
    assert publisher.published_scores[0].raw_earned == 100.0
    assert publisher.published_scores[0].only_if_higher is False
    assert publisher.emitted_completions == [(42, problem.course_id, problem.usage_key)]

    run.refresh_from_db()
    assert run.status == GradingStatus.GRADED.value
    assert run.grade_sync_status == GradeSyncStatus.SYNCED.value
    assert GradingTelemetry.objects.filter(grading_run_id=run.id).count() == 1

    score = UserProblemScore.objects.get(problem=problem, user_id=42)
    assert score.effective_score == 100.0
    assert score.completion_emitted is True

    assert broker.released_slots == [(42, "job-happy")]
    assert broker.cleared_status_keys == ["job-happy"]
    assert broker.invalidated_contests == [77]


@pytest.mark.django_db(transaction=True)
def test_duplicate_delivery_is_idempotent_noop_and_acks() -> None:
    problem, bundle = _create_problem_and_bundle(slug="dup-1")
    sub, run = _create_submission_and_run(problem, bundle, job_id="job-dup")
    broker = FakeBroker()
    publisher = InMemoryGradePublisher()
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)

    msg = _make_submit_msg(sub, run, raw_score=80.0)
    first = processor.process_message(msg)
    second = processor.process_message(msg)

    assert first.should_ack is True
    assert second.should_ack is True
    assert second.was_duplicate is True
    assert len(publisher.published_scores) == 1
    assert GradingTelemetry.objects.filter(grading_run_id=run.id).count() == 1


@pytest.mark.django_db(transaction=True)
def test_out_of_order_verdict_under_last_submission_policy() -> None:
    problem, bundle = _create_problem_and_bundle(
        slug="ooo-1",
        grading_policy=GradingPolicy.LAST_SUBMISSION.value,
    )
    sub1, run1 = _create_submission_and_run(
        problem, bundle, job_id="job-sub1", submitted_at_offset_secs=10
    )
    sub2, run2 = _create_submission_and_run(
        problem, bundle, job_id="job-sub2", submitted_at_offset_secs=60
    )
    broker = FakeBroker()
    publisher = InMemoryGradePublisher()
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)

    # Sub #2 finishes first with 30.0, then Sub #1 finishes later with 100.0.
    res2 = processor.process_message(
        _make_submit_msg(sub2, run2, verdict=Verdict.WA.value, raw_score=30.0)
    )
    res1 = processor.process_message(
        _make_submit_msg(sub1, run1, verdict=Verdict.AC.value, raw_score=100.0)
    )

    assert res2.should_ack is True
    assert res1.should_ack is True
    score = UserProblemScore.objects.get(problem=problem, user_id=42)
    assert score.effective_submission_id == sub2.id
    assert score.effective_score == 30.0
    assert [p.raw_earned for p in publisher.published_scores] == [30.0]


@pytest.mark.django_db(transaction=True)
def test_rejudge_lowering_score_publishes_with_only_if_higher_false() -> None:
    problem, bundle = _create_problem_and_bundle(slug="rejudge-down")
    sub, run1 = _create_submission_and_run(problem, bundle, job_id="job-r1")
    broker = FakeBroker()
    publisher = InMemoryGradePublisher()
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)

    processor.process_message(_make_submit_msg(sub, run1, raw_score=100.0))

    run2 = GradingRun.objects.create(
        job_id="job-r2",
        submission=sub,
        bundle=bundle,
        run_no=2,
        trigger_kind=TriggerKind.REJUDGE.value,
        status=GradingStatus.QUEUED.value,
    )
    sub.latest_grading_run = run2
    sub.save(update_fields=["latest_grading_run"])

    res = processor.process_message(
        _make_submit_msg(sub, run2, verdict=Verdict.WA.value, raw_score=40.0)
    )
    assert res.should_ack is True
    assert res.grade_synced is True
    assert len(publisher.published_scores) == 2
    assert publisher.published_scores[1].raw_earned == 40.0
    assert publisher.published_scores[1].only_if_higher is False
    # Rejudge must not release user pending slot.
    assert (42, "job-r2") not in broker.released_slots


@pytest.mark.django_db(transaction=True)
def test_rejudge_with_unchanged_score_skips_grade_publish() -> None:
    problem, bundle = _create_problem_and_bundle(slug="rejudge-same")
    sub, run1 = _create_submission_and_run(problem, bundle, job_id="job-same-1")
    broker = FakeBroker()
    publisher = InMemoryGradePublisher()
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)

    processor.process_message(_make_submit_msg(sub, run1, raw_score=100.0))
    assert len(publisher.published_scores) == 1

    run2 = GradingRun.objects.create(
        job_id="job-same-2",
        submission=sub,
        bundle=bundle,
        run_no=2,
        trigger_kind=TriggerKind.REJUDGE.value,
        status=GradingStatus.QUEUED.value,
    )
    sub.latest_grading_run = run2
    sub.save(update_fields=["latest_grading_run"])

    res = processor.process_message(_make_submit_msg(sub, run2, raw_score=100.0))
    assert res.should_ack is True
    assert res.grade_synced is False
    assert len(publisher.published_scores) == 1
    run2.refresh_from_db()
    assert run2.grade_sync_status == GradeSyncStatus.SYNCED.value


@pytest.mark.django_db(transaction=True)
def test_late_and_staff_submissions_set_na_and_do_not_publish() -> None:
    problem, bundle = _create_problem_and_bundle(slug="late-staff")
    sub_late, run_late = _create_submission_and_run(
        problem, bundle, job_id="job-late", is_late=True
    )
    sub_staff, run_staff = _create_submission_and_run(
        problem, bundle, job_id="job-staff", user_id=99, is_staff_submission=True
    )
    broker = FakeBroker()
    publisher = InMemoryGradePublisher()
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)

    res_late = processor.process_message(_make_submit_msg(sub_late, run_late, raw_score=100.0))
    res_staff = processor.process_message(_make_submit_msg(sub_staff, run_staff, raw_score=100.0))

    assert res_late.should_ack is True
    assert res_staff.should_ack is True
    assert publisher.published_scores == []
    assert publisher.emitted_completions == []

    run_late.refresh_from_db()
    run_staff.refresh_from_db()
    assert run_late.grade_sync_status == GradeSyncStatus.NA.value
    assert run_staff.grade_sync_status == GradeSyncStatus.NA.value
    assert not UserProblemScore.objects.filter(problem=problem).exists()


@pytest.mark.django_db(transaction=True)
def test_phase2_transient_failure_marks_failed_unacked_then_retries_phase2_only() -> None:
    problem, bundle = _create_problem_and_bundle(slug="phase2-retry")
    sub, run = _create_submission_and_run(problem, bundle, job_id="job-retry")
    broker = FakeBroker()
    publisher = TransactionAssertingPublisher()
    publisher.fail_next_publish_count = 1
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)

    msg = _make_submit_msg(sub, run, raw_score=100.0)
    first = processor.process_message(msg)

    assert first.should_ack is False
    assert first.grade_synced is False
    run.refresh_from_db()
    assert run.status == GradingStatus.GRADED.value
    assert run.grade_sync_status == GradeSyncStatus.FAILED.value
    assert GradingTelemetry.objects.filter(grading_run_id=run.id).count() == 1

    # Redelivery skips Phase 1 rewrite and retries Phase 2 cleanly outside atomic block.
    second = processor.process_message(msg)
    assert second.should_ack is True
    assert second.grade_synced is True
    assert second.was_duplicate is False
    run.refresh_from_db()
    assert run.grade_sync_status == GradeSyncStatus.SYNCED.value
    assert len(publisher.published_scores) == 1
    assert len(publisher.emitted_completions) == 1
    assert all(flag is False for flag in publisher.in_atomic_flags)


@pytest.mark.django_db(transaction=True)
def test_custom_run_and_verify_checker_routing() -> None:
    problem, bundle = _create_problem_and_bundle(slug="routing-1")
    custom_run = CustomRun.objects.create(
        job_id="job-custom-1",
        problem=problem,
        user_id=55,
        language="PY312",
        source_code="print(42)",
        custom_input="",
        status=GradingStatus.QUEUED.value,
    )
    broker = FakeBroker()
    publisher = InMemoryGradePublisher()
    processor = GradingResultProcessor(broker=broker, grade_publisher=publisher)

    custom_msg = GradingResultMessageDTO(
        schema_version=1,
        job_id="job-custom-1",
        idempotency_key=f"custom:{custom_run.id}",
        job_kind=JobKind.CUSTOM_RUN.value,
        submission_id=None,
        grading_run_id=None,
        custom_run_id=custom_run.id,
        bundle_id=None,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=None,
        max_time_ms=15,
        max_memory_kb=2048,
        details=None,
        custom_run_result=CustomRunResultPayloadDTO(
            compile_output="",
            stdout_text="42\n",
            stderr_text="",
            time_ms=15,
            memory_kb=2048,
        ),
        checker_verification_result=None,
        telemetry=TelemetryPayloadDTO(100, 110, 0, 15, 130, "worker-0", False),
    )
    custom_res = processor.process_message(custom_msg)
    assert custom_res.should_ack is True
    custom_run.refresh_from_db()
    assert custom_run.status == GradingStatus.GRADED.value
    assert custom_run.stdout_text == "42\n"
    assert broker.released_slots == [(55, "job-custom-1")]
    assert broker.cleared_status_keys == ["job-custom-1"]

    pending_bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="c" * 64,
        storage_path="bundles/routing-1/ccc.zip",
        archive_size_bytes=512,
        file_count=3,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        verification_status=BundleVerificationStatus.VERIFYING.value,
        uploaded_by_user_id=1,
    )
    verify_msg = GradingResultMessageDTO(
        schema_version=1,
        job_id="job-verify-1",
        idempotency_key=f"bundle:{pending_bundle.id}",
        job_kind=JobKind.VERIFY_CHECKER.value,
        submission_id=None,
        grading_run_id=None,
        custom_run_id=None,
        bundle_id=pending_bundle.id,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=None,
        max_time_ms=None,
        max_memory_kb=None,
        details=None,
        custom_run_result=None,
        checker_verification_result=CheckerVerificationResultPayloadDTO(
            passed=True,
            log="checker compiled and passed self-test",
        ),
        telemetry=TelemetryPayloadDTO(100, 110, 50, 10, 170, "worker-0", False),
    )
    verify_res = processor.process_message(verify_msg)
    assert verify_res.should_ack is True
    pending_bundle.refresh_from_db()
    problem.refresh_from_db()
    assert pending_bundle.verification_status == BundleVerificationStatus.READY.value
    assert problem.active_bundle_id == pending_bundle.id
