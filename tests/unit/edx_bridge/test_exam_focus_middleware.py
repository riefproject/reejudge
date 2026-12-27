from __future__ import annotations

import json
from datetime import timedelta
from urllib.parse import quote

import pytest
from django.contrib.auth import get_user_model
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory

from reejudge.core.enums import ScoringStyle
from reejudge.core.helpers.time_helper import utc_now
from reejudge.edx_bridge.exam_focus_middleware import (
    ExamFocusMiddleware,
    extract_courseware_target,
)
from reejudge.modules.contests.models import Contest, ContestExamSession, ContestProblem
from reejudge.modules.contests.repositories import ContestDeadlineResolver
from reejudge.modules.problems.models import ProblemConfig

User = get_user_model()


def test_extract_courseware_target_parses_all_edx_courseware_patterns() -> None:
    seq_key = "block-v1:Org+C1+2026+type@sequential+block@seq_1"
    vert_key = "block-v1:Org+C1+2026+type@vertical+block@vert_1"

    assert extract_courseware_target(f"/api/courseware/sequence/{quote(seq_key, safe='')}") == (
        "sequence",
        seq_key,
    )
    assert extract_courseware_target(f"/xblock/{vert_key}") == ("xblock", vert_key)
    assert extract_courseware_target(f"/xblock/{vert_key}/handler/submit_code") == (
        "xblock",
        vert_key,
    )
    assert extract_courseware_target(f"/courses/course-v1:Org+C1+2026/xblock/{vert_key}/") == (
        "xblock",
        vert_key,
    )
    assert extract_courseware_target(f"/courses/course-v1:Org+C1+2026/jump_to/{seq_key}") == (
        "xblock",
        seq_key,
    )
    assert extract_courseware_target("/courses/course-v1:Org+C1+2026/courseware/ch1/seq1/") == (
        "courseware",
        "course-v1:Org+C1+2026",
    )
    # Non-courseware shell/API endpoints must never be intercepted.
    assert extract_courseware_target("/api/course_home/v1/navigation/course-v1:Org+C1+2026") is None
    assert extract_courseware_target("/api/reejudge/v1/problems/1/editor-state/") is None
    assert extract_courseware_target("/login") is None


@pytest.mark.django_db
def test_exam_focus_middleware_isolates_courseware_per_user_without_affecting_others() -> None:
    course_a = "course-v1:Polban+MW_A+2026"
    course_b = "course-v1:Polban+MW_B+2026"
    staff = User.objects.create_user(username="mw_staff", password="pw", is_staff=True)
    user_a = User.objects.create_user(username="mw_user_a", password="pw")
    user_b = User.objects.create_user(username="mw_user_b", password="pw")

    seq_exam = f"block-v1:{course_a}+type@sequential+block@exam_seq"
    vert_exam = f"block-v1:{course_a}+type@vertical+block@exam_vert"
    html_exam = f"block-v1:{course_a}+type@html+block@exam_intro"
    prob_exam_uk = f"block-v1:{course_a}+type@reejudge+block@exam_p1"

    seq_other = f"block-v1:{course_a}+type@sequential+block@materi_bab1"
    vert_other = f"block-v1:{course_a}+type@vertical+block@materi_vert1"
    vert_course_b = f"block-v1:{course_b}+type@vertical+block@other_course_vert"

    p_exam = ProblemConfig.objects.create(
        usage_key=prob_exam_uk,
        course_id=course_a,
        slug="mw-exam-p1",
    )
    now = utc_now()
    contest = Contest.objects.create(
        course_id=course_a,
        title="UTS Middleware Test",
        style=ScoringStyle.IOI.value,
        start_time=now - timedelta(minutes=10),
        end_time=now + timedelta(hours=2),
        bound_subsection_usage_key=seq_exam,
        enforce_exam_window=True,
        isolate_exam_session=True,
        is_active=True,
    )
    ContestProblem.objects.create(contest=contest, problem=p_exam, alias="A", sort_order=0)

    resolver = ContestDeadlineResolver()
    allowed_set = frozenset({seq_exam, vert_exam, html_exam, prob_exam_uk})

    def _ok_view(request: HttpRequest) -> HttpResponse:
        del request
        return HttpResponse("OK", status=200)

    middleware = ExamFocusMiddleware(
        _ok_view,
        resolver_provider=lambda: resolver,
        allowed_keys_provider=lambda sub_key, prob_keys: allowed_set,
    )
    rf = RequestFactory()

    # 1) Before User A enters the exam, User A can open Bab 1 materials freely.
    req = rf.get(f"/api/courseware/sequence/{quote(seq_other, safe='')}")
    req.user = user_a
    assert middleware(req).status_code == 200

    # 2) User A opens the Exam Subsection -> automatically activates ContestExamSession!
    req_enter = rf.get(f"/api/courseware/sequence/{quote(seq_exam, safe='')}")
    req_enter.user = user_a
    assert middleware(req_enter).status_code == 200
    assert ContestExamSession.objects.filter(contest=contest, user_id=user_a.id).exists()

    # 3) Inside the active exam session, User A can access exam units (vertical, HTML, XBlock).
    for allowed_path in (
        f"/api/courseware/sequence/{quote(seq_exam, safe='')}",
        f"/xblock/{vert_exam}",
        f"/xblock/{html_exam}",
        f"/xblock/{prob_exam_uk}/handler/submit_code",
    ):
        r = rf.get(allowed_path)
        r.user = user_a
        assert middleware(r).status_code == 200

    # 4) User A trying to open ANY other sequence/unit (HTML/video/other course) -> 409!
    r_seq_other = rf.get(f"/api/courseware/sequence/{quote(seq_other, safe='')}")
    r_seq_other.user = user_a
    resp_seq = middleware(r_seq_other)
    assert resp_seq.status_code == 409
    assert json.loads(resp_seq.content)["error"]["code"] == "EXAM_SESSION_LOCKED"

    r_vert_other = rf.get(f"/xblock/{vert_other}")
    r_vert_other.user = user_a
    resp_vert = middleware(r_vert_other)
    assert resp_vert.status_code == 409
    assert "text/html" in resp_vert["Content-Type"]
    assert "UTS Middleware Test" in resp_vert.content.decode("utf-8")

    r_other_course = rf.get(f"/xblock/{vert_course_b}")
    r_other_course.user = user_a
    assert middleware(r_other_course).status_code == 409

    r_legacy = rf.get(f"/courses/{course_b}/courseware/ch1/seq1/")
    r_legacy.user = user_a
    assert middleware(r_legacy).status_code == 409

    # OPTIONS preflight is never blocked (CORS safety).
    r_opt = rf.options(f"/api/courseware/sequence/{quote(seq_other, safe='')}")
    r_opt.user = user_a
    assert middleware(r_opt).status_code == 200

    # 5) User B (different user_id) and Staff are 100% UNAFFECTED!
    for other_user in (user_b, staff):
        r1 = rf.get(f"/api/courseware/sequence/{quote(seq_other, safe='')}")
        r1.user = other_user
        assert middleware(r1).status_code == 200
        r2 = rf.get(f"/xblock/{vert_other}")
        r2.user = other_user
        assert middleware(r2).status_code == 200

    # 6) Once User A finishes exam, all courseware unlocks immediately!
    resolver.finish_exam_session(contest.id, user_a.id)
    r_after = rf.get(f"/xblock/{vert_other}")
    r_after.user = user_a
    assert middleware(r_after).status_code == 200
