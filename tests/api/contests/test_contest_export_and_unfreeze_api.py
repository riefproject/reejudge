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
def test_unfreeze_endpoint_and_csv_json_export() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="staff_uf", password="pw", is_staff=True)
    learner = user_model.objects.create_user(
        username="lrn_uf",
        password="pw",
        first_name="Budi",
        last_name="Santoso",
    )
    ce_learner = user_model.objects.create_user(username="lrn_ce", password="pw")
    course_id = "course-v1:Polban+CS101+2026"

    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@uf1",
        course_id=course_id,
        slug="uf1",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="b" * 64,
        storage_path="bundles/uf1.zip",
        archive_size_bytes=100,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "test_groups": []},
        uploaded_by_user_id=staff.id,
    )
    now = utc_now()
    contest = Contest.objects.create(
        course_id=course_id,
        title="Frozen Contest",
        style=ScoringStyle.ICPC.value,
        start_time=now - timedelta(hours=2),
        end_time=now + timedelta(hours=1),
        freeze_time=now - timedelta(minutes=30),
    )
    ContestProblem.objects.create(contest=contest, problem=problem, alias="A", sort_order=0)

    sub = Submission.objects.create(
        problem=problem,
        course_id=course_id,
        user_id=learner.id,
        language="PY312",
        is_late=False,
        submitted_at=now - timedelta(minutes=10),
    )
    run = GradingRun.objects.create(
        job_id="job-uf-1",
        submission=sub,
        bundle=bundle,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])

    ce_sub = Submission.objects.create(
        problem=problem,
        course_id=course_id,
        user_id=ce_learner.id,
        language="CPP20",
        is_late=False,
        submitted_at=now - timedelta(minutes=40),
    )
    ce_run = GradingRun.objects.create(
        job_id="job-uf-ce",
        submission=ce_sub,
        bundle=bundle,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.CE.value,
        raw_score=0.0,
    )
    ce_sub.latest_grading_run = ce_run
    ce_sub.save(update_fields=["latest_grading_run"])

    learner_client = APIClient()
    learner_client.force_authenticate(user=learner)
    frozen_res = learner_client.get(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest.id}/leaderboard/"
    )
    assert frozen_res.status_code == 200
    assert frozen_res.data["is_frozen"] is True
    assert frozen_res.data["rows"][0]["problem_cells"][0]["pending_attempts"] == 1
    assert frozen_res.data["rows"][0]["problem_cells"][0]["is_accepted"] is False

    staff_client = APIClient()
    staff_client.force_authenticate(user=staff)
    unfreeze_res = staff_client.post(f"/api/reejudge/v1/admin/contests/{contest.id}/unfreeze/")
    assert unfreeze_res.status_code == 200
    assert unfreeze_res.data["unfrozen_at"] is not None

    after_res = learner_client.get(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest.id}/leaderboard/"
    )
    assert after_res.status_code == 200
    assert after_res.data["is_frozen"] is False
    assert len(after_res.data["rows"]) == 1
    assert after_res.data["rows"][0]["username"] == "lrn_uf"
    assert after_res.data["rows"][0]["participant_name"] == "Budi Santoso"
    assert after_res.data["rows"][0]["problem_cells"][0]["is_accepted"] is True
    assert after_res.data["rows"][0]["problem_cells"][0]["is_first_to_solve"] is True

    csv_res = staff_client.get(
        f"/api/reejudge/v1/admin/contests/{contest.id}/leaderboard/export/?format=csv"
    )
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res["Content-Type"]
    csv_text = csv_res.content.decode("utf-8")
    assert "AC*" in csv_text
    assert "lrn_uf" in csv_text
    assert "Budi Santoso" in csv_text
    assert "lrn_ce" not in csv_text

    json_res = staff_client.get(
        f"/api/reejudge/v1/admin/contests/{contest.id}/leaderboard/export/?format=json"
    )
    assert json_res.status_code == 200
    assert "application/json" in json_res["Content-Type"]
