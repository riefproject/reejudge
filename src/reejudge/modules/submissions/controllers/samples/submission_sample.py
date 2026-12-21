from __future__ import annotations

from drf_spectacular.utils import OpenApiExample

SUBMIT_CODE_REQUEST_EXAMPLE = OpenApiExample(
    name="SubmitCodeRequest",
    value={
        "language": "CPP20",
        "source_code": (
            "#include <iostream>\n"
            "int main() { int a, b; std::cin >> a >> b; std::cout << a + b << '\\n'; }\n"
        ),
    },
    request_only=True,
)

SUBMIT_CODE_RESPONSE_EXAMPLE = OpenApiExample(
    name="SubmitCodeResponse",
    value={
        "submission_id": 45012,
        "grading_run_id": 98421,
        "job_id": "a7f3c2d0-8b1e-4f9a-9c3d-1e2f3a4b5c6d",
        "status": "QUEUED",
        "is_late": False,
        "submitted_at": "2026-12-19T10:00:00Z",
    },
    response_only=True,
    status_codes=["202"],
)

CUSTOM_RUN_REQUEST_EXAMPLE = OpenApiExample(
    name="CustomRunRequest",
    value={
        "language": "PY312",
        "source_code": "a, b = map(int, input().split())\nprint(a + b)\n",
        "custom_input": "3 4\n",
    },
    request_only=True,
)

CUSTOM_RUN_RESPONSE_EXAMPLE = OpenApiExample(
    name="CustomRunResponse",
    value={
        "custom_run_id": 1205,
        "job_id": "b1c2d3e4-8b1e-4f9a-9c3d-1e2f3a4b5c6d",
        "status": "QUEUED",
        "created_at": "2026-12-19T10:01:00Z",
    },
    response_only=True,
    status_codes=["202"],
)

SUBMISSION_STATUS_RESPONSE_EXAMPLE = OpenApiExample(
    name="SubmissionStatusResponse",
    value={
        "submission_id": 45012,
        "grading_run_id": 98421,
        "job_id": "a7f3c2d0-8b1e-4f9a-9c3d-1e2f3a4b5c6d",
        "problem_id": 107,
        "course_id": "course-v1:Polban+CS101+2026",
        "user_id": 42,
        "language": "CPP20",
        "status": "GRADED",
        "verdict": "AC",
        "raw_score": 100.0,
        "max_time_ms": 28,
        "max_memory_kb": 3584,
        "details_json": {"compilation_output": "", "subtask_results": []},
        "is_late": False,
        "is_masked": False,
        "submitted_at": "2026-12-19T10:00:00Z",
        "graded_at": "2026-12-19T10:00:02Z",
    },
    response_only=True,
    status_codes=["200"],
)

CUSTOM_RUN_STATUS_RESPONSE_EXAMPLE = OpenApiExample(
    name="CustomRunStatusResponse",
    value={
        "custom_run_id": 1205,
        "job_id": "b1c2d3e4-8b1e-4f9a-9c3d-1e2f3a4b5c6d",
        "problem_id": 107,
        "user_id": 42,
        "language": "PY312",
        "status": "GRADED",
        "verdict": "OK",
        "time_ms": 18,
        "memory_kb": 9216,
        "compile_output": "",
        "stdout_text": "7\n",
        "stderr_text": "",
        "created_at": "2026-12-19T10:01:00Z",
    },
    response_only=True,
    status_codes=["200"],
)

REJUDGE_RESPONSE_EXAMPLE = OpenApiExample(
    name="RejudgeResponse",
    value={
        "submission_id": 45012,
        "grading_run_id": 98422,
        "run_no": 2,
        "job_id": "c9f8e7d6-8b1e-4f9a-9c3d-1e2f3a4b5c6d",
        "status": "QUEUED",
    },
    response_only=True,
    status_codes=["202"],
)

BULK_REJUDGE_RESPONSE_EXAMPLE = OpenApiExample(
    name="BulkRejudgeResponse",
    value={
        "problem_id": 107,
        "total_rejudged": 2,
        "grading_run_ids": [98422, 98423],
    },
    response_only=True,
    status_codes=["202"],
)

ERROR_MAX_PENDING_EXAMPLE = OpenApiExample(
    name="MaxPendingJobsExceededError",
    value={
        "error": {
            "code": "MAX_PENDING_JOBS_EXCEEDED",
            "message": "Too many pending grading jobs.",
            "details": {"max_pending_jobs": 2},
        }
    },
    response_only=True,
    status_codes=["429"],
)

EDITOR_STATE_RESPONSE_EXAMPLE = OpenApiExample(
    name="EditorStateResponse",
    value={
        "problem_id": 107,
        "allowed_languages": ["C", "CPP20", "PY312"],
        "default_language": "CPP20",
        "default_source_code": "#include <iostream>\nint main() { return 0; }\n",
        "default_source_origin": "LAST_SUBMISSION",
        "last_submission_id": 45012,
        "last_submitted_at": "2026-12-19T10:00:00Z",
        "initial_code_by_language": {
            "C": {
                "source_code": "",
                "origin": "EMPTY",
                "submission_id": None,
                "submitted_at": None,
            },
            "CPP20": {
                "source_code": "#include <iostream>\nint main() { return 0; }\n",
                "origin": "LAST_SUBMISSION",
                "submission_id": 45012,
                "submitted_at": "2026-12-19T10:00:00Z",
            },
            "PY312": {
                "source_code": "# starter code\n",
                "origin": "STARTER_CODE",
                "submission_id": None,
                "submitted_at": None,
            },
        },
        "starter_code": {
            "PY312": "# starter code\n",
        },
    },
    response_only=True,
    status_codes=["200"],
)
