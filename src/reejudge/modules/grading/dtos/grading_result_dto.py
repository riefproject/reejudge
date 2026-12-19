from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from reejudge.core.constants import GRADE_EVENT_TRANSACTION_TYPE


@dataclass(frozen=True, slots=True)
class TelemetryPayloadDTO:
    enqueued_at_ms: int
    picked_up_at_ms: int
    compile_ms: int
    execution_ms: int
    worker_finished_at_ms: int
    worker_id: str
    pch_used: bool

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> TelemetryPayloadDTO:
        return cls(
            enqueued_at_ms=int(raw["enqueued_at_ms"]),
            picked_up_at_ms=int(raw["picked_up_at_ms"]),
            compile_ms=int(raw["compile_ms"]),
            execution_ms=int(raw["execution_ms"]),
            worker_finished_at_ms=int(raw["worker_finished_at_ms"]),
            worker_id=str(raw["worker_id"]),
            pch_used=bool(raw.get("pch_used", False)),
        )


@dataclass(frozen=True, slots=True)
class CustomRunResultPayloadDTO:
    compile_output: str
    stdout_text: str
    stderr_text: str
    time_ms: int
    memory_kb: int

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> CustomRunResultPayloadDTO:
        return cls(
            compile_output=str(raw.get("compile_output", "")),
            stdout_text=str(raw.get("stdout_text", "")),
            stderr_text=str(raw.get("stderr_text", "")),
            time_ms=int(raw.get("time_ms", 0)),
            memory_kb=int(raw.get("memory_kb", 0)),
        )


@dataclass(frozen=True, slots=True)
class CheckerVerificationResultPayloadDTO:
    passed: bool
    log: str

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> CheckerVerificationResultPayloadDTO:
        return cls(
            passed=bool(raw.get("passed", False)),
            log=str(raw.get("log", "")),
        )


@dataclass(frozen=True, slots=True)
class GradingResultMessageDTO:
    schema_version: int
    job_id: str
    idempotency_key: str
    job_kind: str
    submission_id: int | None
    grading_run_id: int | None
    custom_run_id: int | None
    bundle_id: int | None
    status: str
    verdict: str | None
    raw_score: float | None
    max_time_ms: int | None
    max_memory_kb: int | None
    details: dict[str, Any] | None
    custom_run_result: CustomRunResultPayloadDTO | None
    checker_verification_result: CheckerVerificationResultPayloadDTO | None
    telemetry: TelemetryPayloadDTO

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> GradingResultMessageDTO:
        raw_custom = raw.get("custom_run_result")
        raw_checker = raw.get("checker_verification_result")
        raw_details = raw.get("details")
        return cls(
            schema_version=int(raw.get("schema_version", 1)),
            job_id=str(raw["job_id"]),
            idempotency_key=str(raw["idempotency_key"]),
            job_kind=str(raw["job_kind"]),
            submission_id=_opt_int(raw.get("submission_id")),
            grading_run_id=_opt_int(raw.get("grading_run_id")),
            custom_run_id=_opt_int(raw.get("custom_run_id")),
            bundle_id=_opt_int(raw.get("bundle_id")),
            status=str(raw["status"]),
            verdict=str(raw["verdict"]) if raw.get("verdict") is not None else None,
            raw_score=_opt_float(raw.get("raw_score")),
            max_time_ms=_opt_int(raw.get("max_time_ms")),
            max_memory_kb=_opt_int(raw.get("max_memory_kb")),
            details=dict(raw_details) if isinstance(raw_details, Mapping) else None,
            custom_run_result=(
                CustomRunResultPayloadDTO.from_dict(raw_custom)
                if isinstance(raw_custom, Mapping)
                else None
            ),
            checker_verification_result=(
                CheckerVerificationResultPayloadDTO.from_dict(raw_checker)
                if isinstance(raw_checker, Mapping)
                else None
            ),
            telemetry=TelemetryPayloadDTO.from_dict(raw["telemetry"]),
        )


@dataclass(frozen=True, slots=True)
class OfficialSubmissionRunDTO:
    submission_id: int
    grading_run_id: int
    submitted_at: datetime
    status: str
    verdict: str | None
    raw_score: float | None


@dataclass(frozen=True, slots=True)
class ScoreAggregationInputDTO:
    grading_policy: str
    scoring_style: str
    max_score: float
    completion_threshold: float
    official_runs: tuple[OfficialSubmissionRunDTO, ...]


@dataclass(frozen=True, slots=True)
class ScoreAggregationOutputDTO:
    effective_submission_id: int | None
    effective_grading_run_id: int | None
    effective_verdict: str | None
    effective_score: float
    max_score: float
    official_attempt_count: int
    icpc_wrong_before_ac: int
    first_ac_at: datetime | None
    last_affecting_at: datetime | None
    is_completion_satisfied: bool


@dataclass(frozen=True, slots=True)
class GradePublishPayloadDTO:
    user_id: int
    course_id: str
    usage_key: str
    raw_earned: float
    raw_possible: float
    only_if_higher: bool = False
    event_transaction_id: str = ""
    event_transaction_type: str = GRADE_EVENT_TRANSACTION_TYPE


@dataclass(frozen=True, slots=True)
class GradingRunRecordDTO:
    id: int
    job_id: str
    submission_id: int
    problem_id: int
    course_id: str
    usage_key: str
    user_id: int
    bundle_id: int
    run_no: int
    trigger_kind: str
    priority: str
    status: str
    broker_msg_id: str | None
    verdict: str | None
    raw_score: float | None
    max_time_ms: int | None
    max_memory_kb: int | None
    grade_sync_status: str
    is_late: bool
    is_staff_submission: bool
    created_at: datetime
    graded_at: datetime | None


@dataclass(frozen=True, slots=True)
class GradingTelemetryRecordDTO:
    grading_run_id: int
    enqueued_at_ms: int
    picked_up_at_ms: int
    compile_ms: int
    execution_ms: int
    worker_finished_at_ms: int
    persisted_at_ms: int
    worker_id: str
    pch_used: bool


@dataclass(frozen=True, slots=True)
class UserProblemScoreRecordDTO:
    id: int
    problem_id: int
    user_id: int
    effective_submission_id: int | None
    effective_grading_run_id: int | None
    effective_score: float
    max_score: float
    official_attempt_count: int
    icpc_wrong_before_ac: int
    first_ac_at: datetime | None
    last_affecting_at: datetime | None
    completion_emitted: bool


@dataclass(frozen=True, slots=True)
class GradeSyncPlanDTO:
    grading_run_id: int
    submission_id: int
    problem_id: int
    user_id: int
    course_id: str
    usage_key: str
    effective_score: float
    max_score: float
    should_emit_completion: bool


@dataclass(frozen=True, slots=True)
class Phase1SubmitOutcomeDTO:
    should_ack: bool
    was_duplicate: bool
    sync_plan: GradeSyncPlanDTO | None
    user_id: int | None = None
    problem_id: int | None = None
    should_release_pending: bool = False
    should_cleanup_redis: bool = False


@dataclass(frozen=True, slots=True)
class ProcessResultDTO:
    should_ack: bool
    job_kind: str
    job_id: str
    was_duplicate: bool = False
    grade_synced: bool = False


@dataclass(frozen=True, slots=True)
class ReconcileStatsDTO:
    requeued_count: int = 0
    synced_count: int = 0
    failed_count: int = 0


def _opt_int(val: int | float | str | None) -> int | None:
    return int(val) if val is not None else None


def _opt_float(val: int | float | str | None) -> float | None:
    return float(val) if val is not None else None
