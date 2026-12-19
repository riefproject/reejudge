from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from reejudge.core.enums import GradeSyncStatus, GradingPolicy, GradingStatus, ScoringStyle, Verdict
from reejudge.modules.grading.dtos import (
    GradePublishPayloadDTO,
    GradingResultMessageDTO,
    OfficialSubmissionRunDTO,
    ScoreAggregationInputDTO,
)
from reejudge.modules.grading.helpers import (
    compute_effective_score,
    should_emit_completion,
    should_trigger_grade_sync,
)
from reejudge.modules.grading.interfaces import InMemoryGradePublisher


def _ts(offset_secs: int) -> datetime:
    return datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC) + timedelta(seconds=offset_secs)


def test_best_score_picks_highest_and_tie_breaks_to_earliest_affecting_time() -> None:
    runs = (
        OfficialSubmissionRunDTO(
            submission_id=10,
            grading_run_id=100,
            submitted_at=_ts(10),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.WA.value,
            raw_score=40.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=12,
            grading_run_id=102,
            submitted_at=_ts(30),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.OK.value,
            raw_score=80.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=11,
            grading_run_id=101,
            submitted_at=_ts(20),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.OK.value,
            raw_score=80.0,
        ),
    )

    out = compute_effective_score(
        ScoreAggregationInputDTO(
            grading_policy=GradingPolicy.BEST_SCORE.value,
            scoring_style=ScoringStyle.IOI.value,
            max_score=100.0,
            completion_threshold=0.60,
            official_runs=runs,
        )
    )

    assert out.effective_submission_id == 11
    assert out.effective_grading_run_id == 101
    assert out.effective_score == 80.0
    assert out.last_affecting_at == _ts(20)
    assert out.official_attempt_count == 3
    assert out.is_completion_satisfied is True


def test_last_submission_uses_submitted_at_and_id_ignoring_finish_order() -> None:
    # Out-of-order input: submission 20 (later) appears before submission 10 (earlier).
    runs = (
        OfficialSubmissionRunDTO(
            submission_id=20,
            grading_run_id=200,
            submitted_at=_ts(60),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.WA.value,
            raw_score=30.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=10,
            grading_run_id=100,
            submitted_at=_ts(10),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.AC.value,
            raw_score=100.0,
        ),
    )

    out = compute_effective_score(
        ScoreAggregationInputDTO(
            grading_policy=GradingPolicy.LAST_SUBMISSION.value,
            scoring_style=ScoringStyle.IOI.value,
            max_score=100.0,
            completion_threshold=0.60,
            official_runs=runs,
        )
    )

    assert out.effective_submission_id == 20
    assert out.effective_grading_run_id == 200
    assert out.effective_score == 30.0
    assert out.last_affecting_at == _ts(60)
    assert out.first_ac_at == _ts(10)
    assert out.is_completion_satisfied is False


def test_se_ie_excluded_from_attempts_and_ce_se_give_zero_icpc_penalty() -> None:
    runs = (
        OfficialSubmissionRunDTO(
            submission_id=1,
            grading_run_id=11,
            submitted_at=_ts(10),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.CE.value,
            raw_score=0.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=2,
            grading_run_id=12,
            submitted_at=_ts(20),
            status=GradingStatus.SYSTEM_ERROR.value,
            verdict=Verdict.SE.value,
            raw_score=None,
        ),
        OfficialSubmissionRunDTO(
            submission_id=3,
            grading_run_id=13,
            submitted_at=_ts(25),
            status=GradingStatus.GRADED.value,
            verdict="IE",
            raw_score=0.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=4,
            grading_run_id=14,
            submitted_at=_ts(30),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.WA.value,
            raw_score=0.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=5,
            grading_run_id=15,
            submitted_at=_ts(40),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.TLE.value,
            raw_score=0.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=6,
            grading_run_id=16,
            submitted_at=_ts(50),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.AC.value,
            raw_score=100.0,
        ),
        OfficialSubmissionRunDTO(
            submission_id=7,
            grading_run_id=17,
            submitted_at=_ts(60),
            status=GradingStatus.GRADED.value,
            verdict=Verdict.WA.value,
            raw_score=0.0,
        ),
    )

    out = compute_effective_score(
        ScoreAggregationInputDTO(
            grading_policy=GradingPolicy.BEST_SCORE.value,
            scoring_style=ScoringStyle.ICPC.value,
            max_score=100.0,
            completion_threshold=1.0,
            official_runs=runs,
        )
    )

    assert out.official_attempt_count == 5
    assert out.icpc_wrong_before_ac == 2
    assert out.first_ac_at == _ts(50)
    assert out.effective_submission_id == 6
    assert out.effective_score == 100.0
    assert out.is_completion_satisfied is True


def test_completion_rules_for_ioi_thresholds_and_icpc_ac_only() -> None:
    assert should_emit_completion(ScoringStyle.IOI.value, Verdict.OK.value, 60.0, 100.0, 0.60)
    assert not should_emit_completion(ScoringStyle.IOI.value, Verdict.OK.value, 59.9, 100.0, 0.60)
    assert not should_emit_completion(ScoringStyle.IOI.value, Verdict.OK.value, 75.0, 100.0, 0.80)
    assert should_emit_completion(ScoringStyle.IOI.value, Verdict.OK.value, 80.0, 100.0, 0.80)
    assert not should_emit_completion(ScoringStyle.IOI.value, Verdict.AC.value, 0.0, 0.0, 0.60)

    assert should_emit_completion(ScoringStyle.ICPC.value, Verdict.AC.value, 100.0, 100.0, 0.60)
    assert not should_emit_completion(ScoringStyle.ICPC.value, Verdict.OK.value, 100.0, 100.0, 0.60)
    assert not should_emit_completion(ScoringStyle.ICPC.value, Verdict.WA.value, 0.0, 100.0, 0.60)


def test_grade_sync_trigger_suppresses_bulk_rejudge_thundering_herd() -> None:
    assert not should_trigger_grade_sync(
        old_score=80.0,
        new_score=80.0,
        prev_sync_status=GradeSyncStatus.SYNCED.value,
        newly_completed=False,
    )
    assert should_trigger_grade_sync(
        old_score=80.0,
        new_score=50.0,
        prev_sync_status=GradeSyncStatus.SYNCED.value,
        newly_completed=False,
    )
    assert should_trigger_grade_sync(
        old_score=80.0,
        new_score=80.0,
        prev_sync_status=GradeSyncStatus.FAILED.value,
        newly_completed=False,
    )
    assert should_trigger_grade_sync(
        old_score=0.0,
        new_score=0.0,
        prev_sync_status=None,
        newly_completed=False,
    )
    assert should_trigger_grade_sync(
        old_score=60.0,
        new_score=60.0,
        prev_sync_status=GradeSyncStatus.SYNCED.value,
        newly_completed=True,
    )


def test_result_message_dto_and_in_memory_grade_publisher() -> None:
    dto = GradingResultMessageDTO.from_dict(
        {
            "schema_version": 1,
            "job_id": "job-123",
            "idempotency_key": "10:1",
            "job_kind": "SUBMIT",
            "submission_id": 10,
            "grading_run_id": 1,
            "custom_run_id": None,
            "bundle_id": None,
            "status": "GRADED",
            "verdict": "AC",
            "raw_score": 100.0,
            "max_time_ms": 42,
            "max_memory_kb": 4096,
            "details": {"compilation_output": "", "test_data_results": [], "subtask_results": []},
            "custom_run_result": None,
            "checker_verification_result": None,
            "telemetry": {
                "enqueued_at_ms": 1000,
                "picked_up_at_ms": 1020,
                "compile_ms": 150,
                "execution_ms": 42,
                "worker_finished_at_ms": 1220,
                "worker_id": "worker-1",
                "pch_used": True,
            },
        }
    )
    assert dto.job_id == "job-123"
    assert dto.telemetry.pch_used is True

    publisher = InMemoryGradePublisher()
    publisher.fail_next_publish_count = 1
    payload = GradePublishPayloadDTO(
        user_id=7,
        course_id="course-v1:Polban+CS101+2026",
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@p1",
        raw_earned=100.0,
        raw_possible=100.0,
        event_transaction_id="tx-1",
    )
    with pytest.raises(RuntimeError):
        publisher.publish_score(payload)

    publisher.publish_score(payload)
    publisher.emit_completion(7, payload.course_id, payload.usage_key)
    assert publisher.published_scores == [payload]
    assert publisher.emitted_completions == [(7, payload.course_id, payload.usage_key)]
