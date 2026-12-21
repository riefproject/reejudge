from __future__ import annotations

from drf_spectacular.utils import OpenApiExample

PROBLEM_SUMMARY_RESPONSE_EXAMPLE = OpenApiExample(
    name="ProblemSummaryResponse",
    value={
        "problem_id": 107,
        "usage_key": "block-v1:Polban+CS101+2026+type@reejudge+block@a_plus_b",
        "course_id": "course-v1:Polban+CS101+2026",
        "slug": "a-plus-b",
        "has_active_bundle": True,
        "mode": "PRACTICE",
        "grading_type": "BATCH",
        "scoring_style": "IOI",
        "allowed_languages": ["C", "CPP20", "PY312"],
        "starter_code": {
            "CPP20": "#include <iostream>\nint main() {\n    return 0;\n}\n",
        },
        "allow_custom_run": True,
        "max_score": 100.0,
        "due_date": "2026-12-31T16:59:59Z",
    },
    response_only=True,
    status_codes=["200"],
)

PROBLEM_CONFIG_RESPONSE_EXAMPLE = OpenApiExample(
    name="ProblemConfigResponse",
    value={
        "id": 107,
        "usage_key": "block-v1:Polban+CS101+2026+type@reejudge+block@a_plus_b",
        "course_id": "course-v1:Polban+CS101+2026",
        "slug": "a-plus-b",
        "active_bundle_id": 12,
        "mode": "PRACTICE",
        "grading_type": "BATCH",
        "scoring_style": "IOI",
        "grading_policy": "BEST_SCORE",
        "checker_type": "DIFF",
        "float_epsilon": None,
        "time_limit_ms": 2000,
        "memory_limit_kb": 262144,
        "allowed_languages": ["C", "CPP20", "PY312"],
        "starter_code": {
            "CPP20": "#include <iostream>\nint main() {\n    return 0;\n}\n",
        },
        "max_score": 100.0,
        "completion_threshold": 0.6,
        "max_attempts": None,
        "allow_custom_run": True,
        "show_correctness": "ALWAYS",
        "due_date": "2026-12-31T16:59:59Z",
        "reject_late_submissions": False,
        "created_at": "2026-12-01T08:00:00Z",
        "updated_at": "2026-12-10T09:30:00Z",
    },
    response_only=True,
    status_codes=["200"],
)

UPDATE_PROBLEM_CONFIG_REQUEST_EXAMPLE = OpenApiExample(
    name="UpdateProblemConfigRequest",
    value={
        "mode": "EXAM",
        "grading_type": "BATCH",
        "scoring_style": "IOI",
        "grading_policy": "BEST_SCORE",
        "checker_type": "FLOAT_EPSILON",
        "float_epsilon": 1e-6,
        "time_limit_ms": 2500,
        "memory_limit_kb": 262144,
        "allowed_languages": ["C", "CPP20"],
        "starter_code": {
            "CPP20": "#include <iostream>\nint main() {\n    return 0;\n}\n",
        },
        "max_score": 100.0,
        "completion_threshold": 0.7,
        "max_attempts": 10,
        "allow_custom_run": False,
        "show_correctness": "PAST_DUE",
        "due_date": "2026-12-31T16:59:59Z",
        "reject_late_submissions": True,
    },
    request_only=True,
)

ERROR_NOT_FOUND_EXAMPLE = OpenApiExample(
    name="ProblemNotFoundError",
    value={
        "error": {
            "code": "RESOURCE_NOT_FOUND",
            "message": "Problem configuration not found.",
            "details": {"problem_id": 999},
        }
    },
    response_only=True,
    status_codes=["404"],
)

ERROR_INVALID_PAYLOAD_EXAMPLE = OpenApiExample(
    name="InvalidConfigPayloadError",
    value={
        "error": {
            "code": "INVALID_PAYLOAD",
            "message": "time_limit_ms must be between 100 and 10000.",
            "details": {"field": "time_limit_ms"},
        }
    },
    response_only=True,
    status_codes=["400"],
)
