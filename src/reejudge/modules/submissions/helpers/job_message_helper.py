from __future__ import annotations

from typing import Any

from reejudge.core.constants import (
    DEFAULT_COMPILE_MEMORY_LIMIT_KB,
    DEFAULT_COMPILE_TIME_LIMIT_MS,
    DEFAULT_CUSTOM_RUN_MAX_TIME_LIMIT_MS,
    DEFAULT_WALL_TIME_EXTRA_MS,
    GRADING_JOB_SCHEMA_VERSION,
    GRADING_TYPE_BLACKBOX_BATCH,
    GRADING_TYPE_BLACKBOX_FUNCTIONAL,
    GRADING_TYPE_BLACKBOX_INTERACTIVE,
    GRADING_TYPE_BLACKBOX_OUTPUT_ONLY,
)
from reejudge.core.enums import JobKind, ProblemGradingType
from reejudge.modules.problems.dtos.problem_config_dto import ProblemConfigDTO

_PROBLEM_TO_JOB_GRADING_TYPE: dict[str, str] = {
    ProblemGradingType.BATCH.value: GRADING_TYPE_BLACKBOX_BATCH,
    ProblemGradingType.OUTPUT_ONLY.value: GRADING_TYPE_BLACKBOX_OUTPUT_ONLY,
    ProblemGradingType.FUNCTIONAL.value: GRADING_TYPE_BLACKBOX_FUNCTIONAL,
    ProblemGradingType.INTERACTIVE.value: GRADING_TYPE_BLACKBOX_INTERACTIVE,
}


def build_submit_job_message(
    *,
    job_id: str,
    submission_id: int,
    grading_run_id: int,
    problem: ProblemConfigDTO,
    bundle_sha256: str,
    checker_language: str | None,
    language: str,
    source_code: str,
    enqueued_at_ms: int,
) -> dict[str, Any]:
    return {
        "schema_version": GRADING_JOB_SCHEMA_VERSION,
        "job_id": job_id,
        "job_kind": JobKind.SUBMIT.value,
        "submission_id": submission_id,
        "grading_run_id": grading_run_id,
        "custom_run_id": None,
        "bundle_id": None,
        "grading_type": _PROBLEM_TO_JOB_GRADING_TYPE.get(
            problem.grading_type,
            GRADING_TYPE_BLACKBOX_BATCH,
        ),
        "problem_id": problem.id,
        "bundle_sha256": bundle_sha256,
        "language": language,
        "source_code": source_code,
        "custom_input": None,
        "limits": {
            "time_limit_ms": problem.time_limit_ms,
            "memory_limit_kb": problem.memory_limit_kb,
            "wall_time_limit_ms": problem.time_limit_ms + DEFAULT_WALL_TIME_EXTRA_MS,
            "compile_time_limit_ms": DEFAULT_COMPILE_TIME_LIMIT_MS,
            "compile_memory_limit_kb": DEFAULT_COMPILE_MEMORY_LIMIT_KB,
        },
        "scoring": {
            "style": problem.scoring_style,
            "max_score": problem.max_score,
            "checker_type": problem.checker_type,
            "float_epsilon": problem.float_epsilon,
            "checker_language": checker_language,
        },
        "enqueued_at_ms": enqueued_at_ms,
    }


def build_custom_run_job_message(
    *,
    job_id: str,
    custom_run_id: int,
    problem: ProblemConfigDTO,
    language: str,
    source_code: str,
    custom_input: str,
    enqueued_at_ms: int,
    bundle_sha256: str | None = None,
) -> dict[str, Any]:
    effective_tl = min(problem.time_limit_ms, DEFAULT_CUSTOM_RUN_MAX_TIME_LIMIT_MS)
    grading_type = (
        _PROBLEM_TO_JOB_GRADING_TYPE.get(problem.grading_type, GRADING_TYPE_BLACKBOX_BATCH)
        if bundle_sha256 is not None
        else GRADING_TYPE_BLACKBOX_BATCH
    )
    return {
        "schema_version": GRADING_JOB_SCHEMA_VERSION,
        "job_id": job_id,
        "job_kind": JobKind.CUSTOM_RUN.value,
        "submission_id": None,
        "grading_run_id": None,
        "custom_run_id": custom_run_id,
        "bundle_id": None,
        "grading_type": grading_type,
        "problem_id": problem.id,
        "bundle_sha256": bundle_sha256,
        "language": language,
        "source_code": source_code,
        "custom_input": custom_input,
        "limits": {
            "time_limit_ms": effective_tl,
            "memory_limit_kb": problem.memory_limit_kb,
            "wall_time_limit_ms": effective_tl + DEFAULT_WALL_TIME_EXTRA_MS,
            "compile_time_limit_ms": DEFAULT_COMPILE_TIME_LIMIT_MS,
            "compile_memory_limit_kb": DEFAULT_COMPILE_MEMORY_LIMIT_KB,
        },
        "scoring": {
            "style": problem.scoring_style,
            "max_score": problem.max_score,
            "checker_type": problem.checker_type,
            "float_epsilon": problem.float_epsilon,
            "checker_language": None,
        },
        "enqueued_at_ms": enqueued_at_ms,
    }
