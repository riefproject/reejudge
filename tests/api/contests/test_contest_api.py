from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import (
    GradingStatus,
    ScoreboardView,
    ScoringStyle,
    ShowCorrectness,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.contests.controllers import (
    AdminContestDetailController,
    AdminCourseContestCreateController,
    ContestLeaderboardController,
)
from reejudge.modules.contests.repositories import ContestDeadlineResolver
from reejudge.modules.contests.services import ContestService
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.models.submission_model import Submission


def _create_problem_with_bundle(
    course_id: str,
    slug: str,
    *,
    show_correctness: str = ShowCorrectness.ALWAYS.value,
) -> tuple[ProblemConfig, TestcaseBundle]:
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:{course_id}+type@reejudge+block@{slug}",
        course_id=course_id,
        slug=slug,
        show_correctness=show_correctness,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256=slug.encode().hex().ljust(64, "a")[:64],
        storage_path=f"bundles/{slug}/tc.zip",
        archive_size_bytes=128,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    return problem, bundle


def _create_graded_sub(
    problem: ProblemConfig,
    bundle: TestcaseBundle,
    *,
    user_id: int,
    job_id: str,
    verdict: str,
    raw_score: float,
    submitted_at: object,
    is_staff_submission: bool = False,
) -> Submission:
    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=user_id,
        language="CPP20",
        is_staff_submission=is_staff_submission,
        submitted_at=submitted_at,
    )
    run = GradingRun.objects.create(
        job_id=job_id,
        submission=sub,
        bundle=bundle,
        run_no=1,
        status=GradingStatus.GRADED.value,
        verdict=verdict,
        raw_score=raw_score,
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])
    return sub


@pytest.mark.django_db
def test_contest_crud_leaderboard_freeze_staff_exclusion_cache_and_my_submissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    course_id = "course-v1:Polban+CS202+2026"
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="c_staff", password="pw", is_staff=True)
    learner1 = user_model.objects.create_user(username="c_student1", password="pw", is_staff=False)
    learner2 = user_model.objects.create_user(username="c_student2", password="pw", is_staff=False)

    prob_a, bundle_a = _create_problem_with_bundle(course_id, "prob-a")
    prob_practice, bundle_p = _create_problem_with_bundle(
        course_id,
        "prob-practice",
        show_correctness=ShowCorrectness.NEVER.value,
    )

    cache = InMemoryStreamsBroker()
    service = ContestService(scoreboard_cache=cache)
    for ctrl_cls in (
        AdminCourseContestCreateController,
        AdminContestDetailController,
        ContestLeaderboardController,
    ):
        orig_init = ctrl_cls.__init__

        def _make_init(orig: object) -> object:
            def _patched(self: object, **kwargs: object) -> None:
                kwargs["service"] = service
                orig(self, **kwargs)  # type: ignore[operator]

            return _patched

        monkeypatch.setattr(ctrl_cls, "__init__", _make_init(orig_init))

    now = utc_now()
    start = now - timedelta(hours=2)
    freeze = now - timedelta(minutes=30)
    end = now + timedelta(hours=1)

    # Learner cannot create contest -> 403.
    client_learner = APIClient()
    client_learner.force_authenticate(user=learner1)
    forbidden = client_learner.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "Blocked",
            "style": ScoringStyle.ICPC.value,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        format="json",
    )
    assert forbidden.status_code == 403

    # Staff creates ICPC contest with Problem A only (prob_practice excluded).
    client_staff = APIClient()
    client_staff.force_authenticate(user=staff)
    created = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "UTS ICPC",
            "style": ScoringStyle.ICPC.value,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "freeze_time": freeze.isoformat(),
            "wrong_submission_penalty_minutes": 20,
            "problems": [{"problem_id": prob_a.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert created.status_code == 201
    contest_id = created.data["id"]

    # Verify ContestDeadlineResolver implements both deadline & contest lookup ports.
    resolver = ContestDeadlineResolver()
    assert resolver.get_active_contest_end_time(prob_a.id) == end
    assert resolver.get_active_contest_end_time(prob_practice.id) is None
    assert resolver.list_contest_ids_for_problem(prob_a.id) == [contest_id]

    # Submissions: learner1 AC before freeze; learner2 AC after freeze; staff AC; practice AC.
    _create_graded_sub(
        prob_a,
        bundle_a,
        user_id=learner1.id,
        job_id="j-l1-pre",
        verdict=Verdict.AC.value,
        raw_score=100.0,
        submitted_at=start + timedelta(minutes=20),
    )
    _create_graded_sub(
        prob_a,
        bundle_a,
        user_id=learner2.id,
        job_id="j-l2-post",
        verdict=Verdict.AC.value,
        raw_score=100.0,
        submitted_at=freeze + timedelta(minutes=10),
    )
    _create_graded_sub(
        prob_a,
        bundle_a,
        user_id=staff.id,
        job_id="j-staff",
        verdict=Verdict.AC.value,
        raw_score=100.0,
        submitted_at=start + timedelta(minutes=5),
        is_staff_submission=True,
    )
    _create_graded_sub(
        prob_practice,
        bundle_p,
        user_id=learner1.id,
        job_id="j-l1-practice",
        verdict=Verdict.AC.value,
        raw_score=100.0,
        submitted_at=start + timedelta(minutes=10),
    )

    lb_url = f"/api/reejudge/v1/courses/{course_id}/contests/{contest_id}/leaderboard/"

    # Learner receives FROZEN view (learner2 post-freeze submission masked as pending `?`).
    learner_lb = client_learner.get(lb_url)
    assert learner_lb.status_code == 200
    assert learner_lb.data["view"] == ScoreboardView.FROZEN.value
    assert learner_lb.data["is_frozen"] is True
    assert [r["user_id"] for r in learner_lb.data["rows"]] == [learner1.id, learner2.id]
    assert learner_lb.data["rows"][1]["problem_cells"][0]["is_accepted"] is False
    assert learner_lb.data["rows"][1]["problem_cells"][0]["pending_attempts"] == 1
    assert (contest_id, ScoreboardView.FROZEN.value) in cache.scoreboard_cache

    # Staff receives OFFICIAL live view (learner1 & learner2 visible; staff sub excluded).
    staff_lb = client_staff.get(lb_url)
    assert staff_lb.status_code == 200
    assert staff_lb.data["view"] == ScoreboardView.OFFICIAL.value
    assert staff_lb.data["is_frozen"] is False
    assert [r["user_id"] for r in staff_lb.data["rows"]] == [learner1.id, learner2.id]
    assert (contest_id, ScoreboardView.OFFICIAL.value) in cache.scoreboard_cache

    # Admin PATCH invalidates scoreboard cache!
    patched = client_staff.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {"title": "UTS ICPC Updated"},
        format="json",
    )
    assert patched.status_code == 200
    assert patched.data["title"] == "UTS ICPC Updated"
    assert (contest_id, ScoreboardView.OFFICIAL.value) not in cache.scoreboard_cache
    assert (contest_id, ScoreboardView.FROZEN.value) not in cache.scoreboard_cache

    # GET /courses/{course_id}/my-submissions/ returns learner1 history with masking.
    my_subs = client_learner.get(f"/api/reejudge/v1/courses/{course_id}/my-submissions/")
    assert my_subs.status_code == 200
    items = my_subs.data["results"]
    assert len(items) == 2
    by_problem = {item["problem_id"]: item for item in items}
    assert by_problem[prob_a.id]["verdict"] == Verdict.AC.value
    assert by_problem[prob_a.id]["is_masked"] is False
    assert by_problem[prob_practice.id]["verdict"] == "HIDDEN"
    assert by_problem[prob_practice.id]["raw_score"] is None
    assert by_problem[prob_practice.id]["is_masked"] is True


@pytest.mark.django_db
def test_contest_allowed_languages_crud_and_validation() -> None:
    course_id = "course-v1:Polban+CS205+2026"
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="lang_staff", password="pw", is_staff=True)
    learner = user_model.objects.create_user(username="lang_learner", password="pw")
    prob, _ = _create_problem_with_bundle(course_id, "lang-prob")

    now = utc_now()
    start = now - timedelta(hours=1)
    end = now + timedelta(hours=2)

    client = APIClient()
    client.force_authenticate(user=staff)

    # Invalid language code rejected with 400 INVALID_LANGUAGE.
    invalid = client.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "Bad Lang Contest",
            "style": ScoringStyle.IOI.value,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "allowed_languages": ["COBOL"],
            "problems": [{"problem_id": prob.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "INVALID_LANGUAGE"

    # Create contest with explicit allowed_languages override (deduplicated).
    created = client.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "C++ Only Contest",
            "style": ScoringStyle.IOI.value,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "allowed_languages": ["CPP20", "CPP20", "PY312"],
            "problems": [{"problem_id": prob.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert created.status_code == 201
    contest_id = created.json()["id"]
    assert created.json()["allowed_languages"] == ["CPP20", "PY312"]

    # Learner list endpoint exposes allowed_languages.
    client.force_authenticate(user=learner)
    listed = client.get(f"/api/reejudge/v1/courses/{course_id}/contests/")
    assert listed.status_code == 200
    assert listed.json()["results"][0]["allowed_languages"] == ["CPP20", "PY312"]

    # Admin PATCH invalid language rejected; empty list / null clears override.
    client.force_authenticate(user=staff)
    bad_patch = client.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {"allowed_languages": ["UNKNOWN_LANG"]},
        format="json",
    )
    assert bad_patch.status_code == 400
    assert bad_patch.json()["error"]["code"] == "INVALID_LANGUAGE"

    cleared = client.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {"allowed_languages": []},
        format="json",
    )
    assert cleared.status_code == 200
    assert cleared.json()["allowed_languages"] == []

    # Null also resets to inherit ([]).
    re_set = client.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {"allowed_languages": ["CPP20"]},
        format="json",
    )
    assert re_set.status_code == 200
    assert re_set.json()["allowed_languages"] == ["CPP20"]

    cleared_null = client.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {"allowed_languages": None},
        format="json",
    )
    assert cleared_null.status_code == 200
    assert cleared_null.json()["allowed_languages"] == []
