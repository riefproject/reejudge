from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.core.enums import GradingStatus, ScoringStyle, Verdict
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.contests.models.contest_model import Contest
from reejudge.modules.contests.models.contest_problem_model import ContestProblem
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.models.submission_model import Submission


@pytest.mark.django_db
def test_virtual_contest_start_me_and_ghost_leaderboard_isolation() -> None:
    user_model = get_user_model()
    official_user = user_model.objects.create_user(username="off_u", password="pw")
    virtual_user = user_model.objects.create_user(username="virt_u", password="pw")
    course_id = "course-v1:Polban+CS101+2026"

    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@vp1",
        course_id=course_id,
        slug="vp1",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="a" * 64,
        storage_path="bundles/vp1.zip",
        archive_size_bytes=100,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "test_groups": []},
        uploaded_by_user_id=official_user.id,
    )
    now = utc_now()
    contest = Contest.objects.create(
        course_id=course_id,
        title="Past Contest",
        style=ScoringStyle.ICPC.value,
        start_time=now - timedelta(hours=4),
        end_time=now - timedelta(hours=2),
        allow_virtual=True,
    )
    ContestProblem.objects.create(contest=contest, problem=problem, alias="A", sort_order=0)

    # Official submission at +0s (already visible when virtual session starts)
    sub_off = Submission.objects.create(
        problem=problem,
        course_id=course_id,
        user_id=official_user.id,
        language="PY312",
        is_late=False,
        submitted_at=contest.start_time,
    )
    run_off = GradingRun.objects.create(
        job_id="job-off-1",
        submission=sub_off,
        bundle=bundle,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    sub_off.latest_grading_run = run_off
    sub_off.save(update_fields=["latest_grading_run"])

    client = APIClient()
    client.force_authenticate(user=virtual_user)

    start_res = client.post(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest.id}/virtual/start/"
    )
    assert start_res.status_code == 201
    assert start_res.data["user_id"] == virtual_user.id

    me_res = client.get(f"/api/reejudge/v1/courses/{course_id}/contests/{contest.id}/virtual/me/")
    assert me_res.status_code == 200
    assert me_res.data["id"] == start_res.data["id"]

    # Virtual user submits after contest.end_time (late=True)
    sub_virt = Submission.objects.create(
        problem=problem,
        course_id=course_id,
        user_id=virtual_user.id,
        language="PY312",
        is_late=True,
        submitted_at=utc_now(),
    )
    run_virt = GradingRun.objects.create(
        job_id="job-virt-1",
        submission=sub_virt,
        bundle=bundle,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    sub_virt.latest_grading_run = run_virt
    sub_virt.save(update_fields=["latest_grading_run"])

    # Official leaderboard must remain clean (only official_user)
    off_board = client.get(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest.id}/leaderboard/"
    )
    assert off_board.status_code == 200
    assert [r["user_id"] for r in off_board.data["rows"]] == [official_user.id]

    # Virtual leaderboard includes both, marking virtual_user with is_virtual=True
    virt_board = client.get(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest.id}/leaderboard/?mode=VIRTUAL"
    )
    assert virt_board.status_code == 200
    assert virt_board.data["view"] == "VIRTUAL"
    by_uid = {r["user_id"]: r for r in virt_board.data["rows"]}
    assert by_uid[official_user.id]["is_virtual"] is False
    assert by_uid[virtual_user.id]["is_virtual"] is True
