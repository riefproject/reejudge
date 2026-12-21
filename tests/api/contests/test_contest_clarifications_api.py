from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.core.enums import ScoringStyle
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.contests.models.contest_model import Contest
from reejudge.modules.contests.models.contest_problem_model import ContestProblem
from reejudge.modules.problems.models.problem_config_model import ProblemConfig


@pytest.mark.django_db
def test_clarifications_privacy_private_answer_broadcast_and_announcement() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="staff_cl", password="pw", is_staff=True)
    learner1 = user_model.objects.create_user(username="lrn1_cl", password="pw")
    learner2 = user_model.objects.create_user(username="lrn2_cl", password="pw")
    course_id = "course-v1:Polban+CS101+2026"

    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@cl1",
        course_id=course_id,
        slug="cl1",
    )
    now = utc_now()
    contest = Contest.objects.create(
        course_id=course_id,
        title="Clarification Contest",
        style=ScoringStyle.ICPC.value,
        start_time=now - timedelta(hours=1),
        end_time=now + timedelta(hours=2),
    )
    ContestProblem.objects.create(contest=contest, problem=problem, alias="A", sort_order=0)

    c1 = APIClient()
    c1.force_authenticate(user=learner1)
    c2 = APIClient()
    c2.force_authenticate(user=learner2)
    cs = APIClient()
    cs.force_authenticate(user=staff)

    learner_url = f"/api/reejudge/v1/courses/{course_id}/contests/{contest.id}/clarifications/"
    q1 = c1.post(
        learner_url, {"problem_id": problem.id, "question": "Is 0 allowed?"}, format="json"
    )
    assert q1.status_code == 201
    q1_id = q1.data["id"]

    q2 = c2.post(learner_url, {"question": "What is time limit?"}, format="json")
    assert q2.status_code == 201
    q2_id = q2.data["id"]

    # Staff sees both
    staff_list = cs.get(f"/api/reejudge/v1/admin/contests/{contest.id}/clarifications/")
    assert staff_list.status_code == 200
    assert len(staff_list.data["results"]) == 2

    # Staff answers q1 privately -> learner2 must NOT see q1
    ans1 = cs.post(
        f"/api/reejudge/v1/admin/contests/{contest.id}/clarifications/{q1_id}/answer/",
        {"answer": "No comment.", "is_broadcast": False},
        format="json",
    )
    assert ans1.status_code == 200
    assert ans1.data["is_broadcast"] is False

    l2_ids = [item["id"] for item in c2.get(learner_url).data["results"]]
    assert q2_id in l2_ids
    assert q1_id not in l2_ids

    # Staff answers q2 with broadcast=True + creates an announcement -> learner1 sees both
    ans2 = cs.post(
        f"/api/reejudge/v1/admin/contests/{contest.id}/clarifications/{q2_id}/answer/",
        {"answer": "2 seconds.", "is_broadcast": True},
        format="json",
    )
    assert ans2.status_code == 200
    assert ans2.data["is_broadcast"] is True

    ann = cs.post(
        f"/api/reejudge/v1/admin/contests/{contest.id}/announcements/",
        {"message": "Sample 2 fixed."},
        format="json",
    )
    assert ann.status_code == 201
    assert ann.data["is_broadcast"] is True

    l1_ids = [item["id"] for item in c1.get(learner_url).data["results"]]
    assert set(l1_ids) == {q1_id, q2_id, ann.data["id"]}
