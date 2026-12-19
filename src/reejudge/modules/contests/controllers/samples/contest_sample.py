from __future__ import annotations

from drf_spectacular.utils import OpenApiExample

CREATE_CONTEST_REQUEST_EXAMPLE = OpenApiExample(
    name="CreateContestRequest",
    value={
        "title": "UTS Praktikum Algoritma 2026",
        "style": "ICPC",
        "start_time": "2026-12-20T08:00:00Z",
        "end_time": "2026-12-20T11:00:00Z",
        "freeze_time": "2026-12-20T10:00:00Z",
        "wrong_submission_penalty_minutes": 20,
        "is_active": True,
        "problems": [
            {"problem_id": 101, "alias": "A", "sort_order": 0},
            {"problem_id": 102, "alias": "B", "sort_order": 1},
        ],
    },
    request_only=True,
)

LEADERBOARD_RESPONSE_EXAMPLE = OpenApiExample(
    name="ContestLeaderboardResponse",
    value={
        "contest_id": 1,
        "course_id": "course-v1:Polban+CS101+2026",
        "title": "UTS Praktikum Algoritma 2026",
        "style": "ICPC",
        "view": "OFFICIAL",
        "is_frozen": False,
        "generated_at": "2026-12-20T09:15:00Z",
        "problems": [{"problem_id": 101, "alias": "A", "sort_order": 0, "max_score": 100.0}],
        "rows": [
            {
                "rank": 1,
                "user_id": 42,
                "total_accepted": 1,
                "total_penalty": 35,
                "total_score": 100.0,
                "last_accepted_at": "2026-12-20T08:15:00Z",
                "last_affecting_at": None,
                "problem_cells": [
                    {
                        "problem_id": 101,
                        "alias": "A",
                        "verdict": "AC",
                        "score": 100.0,
                        "is_accepted": True,
                        "wrong_attempts_before_ac": 1,
                        "accepted_penalty_minutes": 35,
                    }
                ],
            }
        ],
    },
    response_only=True,
    status_codes=["200"],
)
