from __future__ import annotations

from typing import Any

from reejudge.core.constants import (
    DEFAULT_COMPILE_MEMORY_LIMIT_KB,
    DEFAULT_COMPILE_TIME_LIMIT_MS,
    DEFAULT_WALL_TIME_EXTRA_MS,
    GRADING_JOB_SCHEMA_VERSION,
    GRADING_TYPE_BLACKBOX_BATCH,
    GRADING_TYPE_BLACKBOX_INTERACTIVE,
)
from reejudge.core.enums import JobKind
from reejudge.modules.bundles.dtos.bundle_dto import BundleGradingTargetDTO
from reejudge.modules.problems.dtos.problem_config_dto import ProblemConfigDTO


def _build_verify_program_job_message(
    *,
    job_id: str,
    job_kind: JobKind,
    grading_type: str,
    bundle_id: int,
    problem: ProblemConfigDTO | BundleGradingTargetDTO,
    bundle_sha256: str,
    program_language: str,
    enqueued_at_ms: int,
) -> dict[str, Any]:
    worker_problem_id = (
        problem.problem_id if isinstance(problem, BundleGradingTargetDTO) else problem.id
    )
    return {
        "schema_version": GRADING_JOB_SCHEMA_VERSION,
        "job_id": job_id,
        "job_kind": job_kind.value,
        "submission_id": None,
        "grading_run_id": None,
        "custom_run_id": None,
        "bundle_id": bundle_id,
        "grading_type": grading_type,
        "problem_id": worker_problem_id,
        "bundle_sha256": bundle_sha256,
        "language": program_language,
        "source_code": "",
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
            "checker_language": program_language,
        },
        "enqueued_at_ms": enqueued_at_ms,
    }


def build_verify_checker_job_message(
    *,
    job_id: str,
    bundle_id: int,
    problem: ProblemConfigDTO | BundleGradingTargetDTO,
    bundle_sha256: str,
    checker_language: str,
    enqueued_at_ms: int,
) -> dict[str, Any]:
    return _build_verify_program_job_message(
        job_id=job_id,
        job_kind=JobKind.VERIFY_CHECKER,
        grading_type=GRADING_TYPE_BLACKBOX_BATCH,
        bundle_id=bundle_id,
        problem=problem,
        bundle_sha256=bundle_sha256,
        program_language=checker_language,
        enqueued_at_ms=enqueued_at_ms,
    )


def build_verify_communicator_job_message(
    *,
    job_id: str,
    bundle_id: int,
    problem: ProblemConfigDTO | BundleGradingTargetDTO,
    bundle_sha256: str,
    communicator_language: str,
    enqueued_at_ms: int,
) -> dict[str, Any]:
    return _build_verify_program_job_message(
        job_id=job_id,
        job_kind=JobKind.VERIFY_COMMUNICATOR,
        grading_type=GRADING_TYPE_BLACKBOX_INTERACTIVE,
        bundle_id=bundle_id,
        problem=problem,
        bundle_sha256=bundle_sha256,
        program_language=communicator_language,
        enqueued_at_ms=enqueued_at_ms,
    )
