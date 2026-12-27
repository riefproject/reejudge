from __future__ import annotations

from datetime import timedelta
from urllib.parse import quote

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import (
    GradingStatus,
    LanguageCode,
    ProblemGradingType,
    ScoreboardVisibility,
    ScoringStyle,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.problems.models import BankProblem, ProblemConfig
from reejudge.modules.submissions.models import Submission, SubmissionSource

User = get_user_model()


def _create_linked_problem(
    *,
    course_id: str,
    slug: str,
    bank: BankProblem | None = None,
) -> tuple[ProblemConfig, TestcaseBundle]:
    if bank is None:
        problem = ProblemConfig.objects.create(
            usage_key=f"block-v1:{course_id}+type@reejudge+block@{slug}",
            course_id=course_id,
            slug=slug,
            title=f"Title {slug}",
            allowed_languages=[LanguageCode.CPP20.value, LanguageCode.PY312.value],
            allow_custom_run=True,
        )
        bundle = TestcaseBundle.objects.create(
            problem=problem,
            sha256=slug.encode().hex().ljust(64, "a")[:64],
            storage_path=f"reejudge/bundles/{slug}.zip",
            archive_size_bytes=128,
            file_count=2,
            manifest_json={
                "schema_version": 1,
                "mode": "BATCH",
                "subtasks": [],
                "test_groups": [],
            },
            uploaded_by_user_id=1,
        )
        problem.bank_problem.active_bundle = bundle
        problem.bank_problem.save(update_fields=["active_bundle"])
        return problem, bundle

    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:{course_id}+type@reejudge+block@{slug}",
        course_id=course_id,
        slug=slug,
        title=f"Title {slug}",
        bank_problem=bank,
        allow_custom_run=True,
    )
    assert bank.active_bundle is not None
    return problem, bank.active_bundle


def _create_submission(
    *,
    problem: ProblemConfig,
    bundle: TestcaseBundle,
    user_id: int,
    job_id: str,
    submitted_at: object,
    source_code: str = "int main() { return 0; }\n",
) -> Submission:
    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=user_id,
        language=LanguageCode.CPP20.value,
        submitted_at=submitted_at,
    )
    SubmissionSource.objects.create(
        submission=sub,
        source_code=source_code,
        source_size_bytes=len(source_code.encode("utf-8")),
        source_sha256="c" * 64,
    )
    run = GradingRun.objects.create(
        job_id=job_id,
        submission=sub,
        bundle=bundle,
        run_no=1,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])
    return sub


@pytest.mark.django_db
def test_phase1_prestart_anti_leak_and_bank_problem_submission_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = InMemoryStreamsBroker()
    for target in (
        "reejudge.modules.submissions.services.submission_service.RedisStreamsBrokerClient",
        "reejudge.modules.submissions.services.custom_run_service.RedisStreamsBrokerClient",
        "reejudge.modules.submissions.services.status_polling_service.RedisStreamsBrokerClient",
        "reejudge.modules.contests.services.contest_service.RedisStreamsBrokerClient",
    ):
        monkeypatch.setattr(target, lambda: broker)

    course_id = "course-v1:Polban+ISO101+2026"
    staff = User.objects.create_user(username="iso_staff", password="pw", is_staff=True)
    learner = User.objects.create_user(username="iso_learner", password="pw")

    # Shared Bank Problem linked to Practice unit AND Exam unit, plus an unrelated problem.
    p_practice, bundle_shared = _create_linked_problem(course_id=course_id, slug="shared-practice")
    p_exam, _ = _create_linked_problem(
        course_id=course_id,
        slug="shared-exam",
        bank=p_practice.bank_problem,
    )
    p_other, bundle_other = _create_linked_problem(course_id=course_id, slug="unrelated-prob")

    now = utc_now()
    # Prior submissions from yesterday on practice sibling, exam unit itself, and unrelated problem.
    sub_practice_old = _create_submission(
        problem=p_practice,
        bundle=bundle_shared,
        user_id=learner.id,
        job_id="job-iso-prac-old",
        submitted_at=now - timedelta(days=1),
        source_code="// OLD PRACTICE AC\n",
    )
    sub_exam_pre = _create_submission(
        problem=p_exam,
        bundle=bundle_shared,
        user_id=learner.id,
        job_id="job-iso-exam-pre",
        submitted_at=now - timedelta(hours=5),
        source_code="// PRE EXAM CODE\n",
    )
    sub_other_old = _create_submission(
        problem=p_other,
        bundle=bundle_other,
        user_id=learner.id,
        job_id="job-iso-other-old",
        submitted_at=now - timedelta(days=1),
        source_code="// UNRELATED CODE\n",
    )

    client_staff = APIClient()
    client_staff.force_authenticate(user=staff)
    client_learner = APIClient()
    client_learner.force_authenticate(user=learner)

    # Create upcoming enforced exam (isolate_exam_session=False to test Phase 1 independently!).
    created = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "UTS Anti-Leak",
            "style": ScoringStyle.IOI.value,
            "start_time": (now + timedelta(hours=1)).isoformat(),
            "end_time": (now + timedelta(hours=3)).isoformat(),
            "enforce_exam_window": True,
            "isolate_exam_session": False,
            "scoreboard_visibility": ScoreboardVisibility.PUBLIC.value,
            "problems": [{"problem_id": p_exam.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert created.status_code == 201
    contest_id = created.json()["id"]

    # --- 1) BEFORE start_time: no problem leaks, practice sibling stays open (no spoiler) ---
    learner_contests = client_learner.get(f"/api/reejudge/v1/courses/{course_id}/contests/").json()
    assert learner_contests["results"][0]["problems"] == []
    staff_contests = client_staff.get(f"/api/reejudge/v1/courses/{course_id}/contests/").json()
    assert len(staff_contests["results"][0]["problems"]) == 1

    lb_pre = client_learner.get(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest_id}/leaderboard/"
    )
    assert lb_pre.status_code == 403
    assert lb_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    uk_pre = client_learner.get(
        f"/api/reejudge/v1/problems/by-usage-key/?usage_key={quote(p_exam.usage_key, safe='')}"
    )
    assert uk_pre.status_code == 403
    assert uk_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    hist_pre = client_learner.get(f"/api/reejudge/v1/problems/{p_exam.id}/submissions/")
    assert hist_pre.status_code == 403
    assert hist_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    # Practice sibling is NOT locked before start_time (doesn't reveal exam contents).
    assert (
        client_learner.get(f"/api/reejudge/v1/problems/{p_practice.id}/editor-state/").status_code
        == 200
    )

    # --- 2) DURING active exam window: sibling bank unit & prior submissions locked ---
    client_staff.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {
            "start_time": (now - timedelta(minutes=15)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
        },
        format="json",
    )

    # Sibling unit sharing same bank_problem_id is locked (403 EXAM_BANK_LOCKED).
    for url in (
        f"/api/reejudge/v1/problems/by-usage-key/?usage_key={quote(p_practice.usage_key, safe='')}",
        f"/api/reejudge/v1/problems/{p_practice.id}/editor-state/",
        f"/api/reejudge/v1/problems/{p_practice.id}/samples/",
        f"/api/reejudge/v1/problems/{p_practice.id}/submissions/",
    ):
        resp = client_learner.get(url)
        assert resp.status_code == 403, f"Expected 403 for {url}, got {resp.status_code}"
        assert resp.json()["error"]["code"] == "EXAM_BANK_LOCKED"

    sub_sib = client_learner.post(
        f"/api/reejudge/v1/problems/{p_practice.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() {}\n"},
        format="json",
    )
    assert sub_sib.status_code == 403
    assert sub_sib.json()["error"]["code"] == "EXAM_BANK_LOCKED"

    # Prior submissions for the shared bank problem are hidden from My Submissions
    # and blocked on direct detail/status access!
    my_subs = client_learner.get(f"/api/reejudge/v1/courses/{course_id}/my-submissions/").json()[
        "results"
    ]
    my_sub_ids = {item["submission_id"] for item in my_subs}
    assert sub_practice_old.id not in my_sub_ids
    assert sub_exam_pre.id not in my_sub_ids
    assert sub_other_old.id in my_sub_ids

    for locked_sub_id in (sub_practice_old.id, sub_exam_pre.id):
        det = client_learner.get(f"/api/reejudge/v1/submissions/{locked_sub_id}/")
        assert det.status_code == 403
        assert det.json()["error"]["code"] == "EXAM_SUBMISSION_LOCKED"
        st = client_learner.get(f"/api/reejudge/v1/submissions/{locked_sub_id}/status/")
        assert st.status_code == 403
        assert st.json()["error"]["code"] == "EXAM_SUBMISSION_LOCKED"

    # Exam problem itself is open AND editor-state does NOT pre-load pre-exam submission code!
    es_exam = client_learner.get(f"/api/reejudge/v1/problems/{p_exam.id}/editor-state/")
    assert es_exam.status_code == 200
    assert es_exam.json()["default_source_origin"] == "EMPTY"
    assert es_exam.json()["default_source_code"] == ""

    # New submission during the exam IS visible & accessible.
    new_sub_resp = client_learner.post(
        f"/api/reejudge/v1/problems/{p_exam.id}/submissions/",
        {"language": "CPP20", "source_code": "// DURING EXAM\nint main() {}\n"},
        format="json",
    )
    assert new_sub_resp.status_code == 202
    new_sub_id = new_sub_resp.json()["submission_id"]
    assert client_learner.get(f"/api/reejudge/v1/submissions/{new_sub_id}/").status_code == 200

    # Staff still sees everything unblocked.
    assert (
        client_staff.get(f"/api/reejudge/v1/submissions/{sub_practice_old.id}/").status_code == 200
    )

    # --- 3) AFTER end_time: sibling unit & old submissions automatically unlock ---
    client_staff.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {
            "start_time": (now - timedelta(hours=3)).isoformat(),
            "end_time": (now - timedelta(minutes=1)).isoformat(),
        },
        format="json",
    )
    assert (
        client_learner.get(f"/api/reejudge/v1/problems/{p_practice.id}/editor-state/").status_code
        == 200
    )
    assert (
        client_learner.get(f"/api/reejudge/v1/submissions/{sub_practice_old.id}/").status_code
        == 200
    )


@pytest.mark.django_db
def test_phase2_per_user_exam_focus_session_lock_409_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = InMemoryStreamsBroker()
    for target in (
        "reejudge.modules.submissions.services.submission_service.RedisStreamsBrokerClient",
        "reejudge.modules.submissions.services.custom_run_service.RedisStreamsBrokerClient",
        "reejudge.modules.submissions.services.status_polling_service.RedisStreamsBrokerClient",
        "reejudge.modules.contests.services.contest_service.RedisStreamsBrokerClient",
    ):
        monkeypatch.setattr(target, lambda: broker)

    course_a = "course-v1:Polban+FOCUS_A+2026"
    course_b = "course-v1:Polban+FOCUS_B+2026"
    staff = User.objects.create_user(username="foc_staff", password="pw", is_staff=True)
    user_a = User.objects.create_user(username="foc_user_a", password="pw")
    user_b = User.objects.create_user(username="foc_user_b", password="pw")

    p_exam, _ = _create_linked_problem(course_id=course_a, slug="focus-exam-a")
    p_other_same_course, bundle_other = _create_linked_problem(
        course_id=course_a,
        slug="focus-other-a",
    )
    p_other_course, _ = _create_linked_problem(course_id=course_b, slug="focus-other-b")

    now = utc_now()
    sub_a_old = _create_submission(
        problem=p_other_same_course,
        bundle=bundle_other,
        user_id=user_a.id,
        job_id="job-foc-a-old",
        submitted_at=now - timedelta(hours=2),
    )

    client_staff = APIClient()
    client_staff.force_authenticate(user=staff)
    client_a = APIClient()
    client_a.force_authenticate(user=user_a)
    client_b = APIClient()
    client_b.force_authenticate(user=user_b)

    # Create active enforced exam with isolate_exam_session defaulted to True.
    created = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_a}/contests/",
        {
            "title": "UAS Focus Lock",
            "style": ScoringStyle.ICPC.value,
            "start_time": (now - timedelta(minutes=10)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
            "enforce_exam_window": True,
            "problems": [{"problem_id": p_exam.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert created.status_code == 201
    assert created.json()["isolate_exam_session"] is True
    contest_id = created.json()["id"]

    # Before User A enters the exam, neither User A nor User B has an active session lock.
    assert client_a.get("/api/reejudge/v1/exam-sessions/active/").json()["active_session"] is None
    assert (
        client_a.get(
            f"/api/reejudge/v1/problems/{p_other_same_course.id}/editor-state/"
        ).status_code
        == 200
    )

    # User A enters the exam problem -> triggers per-user Exam Focus Session for User A ONLY!
    assert client_a.get(f"/api/reejudge/v1/problems/{p_exam.id}/editor-state/").status_code == 200
    active_a = client_a.get("/api/reejudge/v1/exam-sessions/active/").json()["active_session"]
    assert active_a is not None
    assert active_a["contest_id"] == contest_id
    assert active_a["allowed_problem_ids"] == [p_exam.id]

    # User A is now 409 EXAM_SESSION_LOCKED on unrelated problems (same course AND cross-course)
    # and on old submissions!
    for blocked_url in (
        f"/api/reejudge/v1/problems/{p_other_same_course.id}/editor-state/",
        "/api/reejudge/v1/problems/by-usage-key/?usage_key="
        f"{quote(p_other_same_course.usage_key, safe='')}",
        f"/api/reejudge/v1/problems/{p_other_course.id}/editor-state/",
        f"/api/reejudge/v1/problems/{p_other_same_course.id}/samples/",
        f"/api/reejudge/v1/problems/{p_other_same_course.id}/submissions/",
        f"/api/reejudge/v1/submissions/{sub_a_old.id}/",
        f"/api/reejudge/v1/submissions/{sub_a_old.id}/status/",
    ):
        resp = client_a.get(blocked_url)
        assert resp.status_code == 409, f"Expected 409 on {blocked_url}, got {resp.status_code}"
        assert resp.json()["error"]["code"] == "EXAM_SESSION_LOCKED"

    post_other = client_a.post(
        f"/api/reejudge/v1/problems/{p_other_same_course.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() {}\n"},
        format="json",
    )
    assert post_other.status_code == 409
    assert post_other.json()["error"]["code"] == "EXAM_SESSION_LOCKED"

    # My Submissions for User A hides old submissions during focus session.
    subs_a = client_a.get(f"/api/reejudge/v1/courses/{course_a}/my-submissions/").json()["results"]
    assert all(item["submission_id"] != sub_a_old.id for item in subs_a)

    # User A CAN still submit to the active exam problem!
    exam_sub = client_a.post(
        f"/api/reejudge/v1/problems/{p_exam.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() { return 0; }\n"},
        format="json",
    )
    assert exam_sub.status_code == 202

    # User B (different user_id) is 100% UNAFFECTED!
    assert client_b.get("/api/reejudge/v1/exam-sessions/active/").json()["active_session"] is None
    assert (
        client_b.get(
            f"/api/reejudge/v1/problems/{p_other_same_course.id}/editor-state/"
        ).status_code
        == 200
    )
    assert (
        client_b.get(f"/api/reejudge/v1/problems/{p_other_course.id}/editor-state/").status_code
        == 200
    )

    # User A finishes exam early -> 409 lock releases immediately, but exam submit is now ENDED!
    fin = client_a.post(
        f"/api/reejudge/v1/courses/{course_a}/contests/{contest_id}/exam-session/finish/"
    )
    assert fin.status_code == 200
    assert fin.json()["finished_at"] is not None
    assert client_a.get("/api/reejudge/v1/exam-sessions/active/").json()["active_session"] is None
    assert (
        client_a.get(
            f"/api/reejudge/v1/problems/{p_other_same_course.id}/editor-state/"
        ).status_code
        == 200
    )
    assert client_a.get(f"/api/reejudge/v1/submissions/{sub_a_old.id}/").status_code == 200

    # User A cannot submit again to the finished exam (403 CONTEST_ENDED).
    re_sub = client_a.post(
        f"/api/reejudge/v1/problems/{p_exam.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() {}\n"},
        format="json",
    )
    assert re_sub.status_code == 403
    assert re_sub.json()["error"]["code"] == "CONTEST_ENDED"

    # Admin releases User A's exam session -> User A can re-enter while window is still open!
    rel = client_staff.post(
        f"/api/reejudge/v1/admin/contests/{contest_id}/exam-sessions/{user_a.id}/release/"
    )
    assert rel.status_code == 200
    assert rel.json()["released"] is True
    assert (
        client_a.post(
            f"/api/reejudge/v1/problems/{p_exam.id}/submissions/",
            {"language": "CPP20", "source_code": "int main() {}\n"},
            format="json",
        ).status_code
        == 202
    )


@pytest.mark.django_db
def test_overlapping_active_exams_sharing_bank_problem_do_not_cross_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = InMemoryStreamsBroker()
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.submission_service.RedisStreamsBrokerClient",
        lambda: broker,
    )

    staff = User.objects.create_user(username="staff_overlap", password="pw", is_staff=True)
    learner = User.objects.create_user(username="learner_overlap", password="pw", is_staff=False)
    course_id = "course-v1:Test+OVL101+2026_1"

    p_practice, bundle = _create_linked_problem(course_id=course_id, slug="ovl-practice")
    bank = p_practice.bank_problem
    p_midterm, _ = _create_linked_problem(course_id=course_id, slug="ovl-midterm", bank=bank)
    p_final, _ = _create_linked_problem(course_id=course_id, slug="ovl-final", bank=bank)

    now = utc_now()
    sub_practice_old = _create_submission(
        problem=p_practice,
        bundle=bundle,
        user_id=learner.id,
        job_id="ovl-practice-old",
        submitted_at=now - timedelta(days=1),
    )
    sub_midterm_pre_exam = _create_submission(
        problem=p_midterm,
        bundle=bundle,
        user_id=learner.id,
        job_id="ovl-midterm-pre",
        submitted_at=now - timedelta(hours=3),
    )

    client_staff = APIClient()
    client_staff.force_authenticate(user=staff)
    client_learner = APIClient()
    client_learner.force_authenticate(user=learner)

    c_final = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "Final Exam",
            "style": ScoringStyle.ICPC.value,
            "start_time": (now - timedelta(hours=12)).isoformat(),
            "end_time": (now + timedelta(days=3)).isoformat(),
            "enforce_exam_window": True,
            "isolate_exam_session": False,
            "scoreboard_visibility": ScoreboardVisibility.PUBLIC.value,
            "problems": [{"problem_id": p_final.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert c_final.status_code == 201
    final_contest_id = c_final.json()["id"]

    c_midterm = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "Midterm Exam",
            "style": ScoringStyle.ICPC.value,
            "start_time": (now - timedelta(minutes=30)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
            "enforce_exam_window": True,
            "isolate_exam_session": False,
            "scoreboard_visibility": ScoreboardVisibility.PUBLIC.value,
            "problems": [{"problem_id": p_midterm.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert c_midterm.status_code == 201
    midterm_contest_id = c_midterm.json()["id"]

    # Both active overlapping exams must be accessible (not mutually deadlocked).
    for prob, cid in ((p_midterm, midterm_contest_id), (p_final, final_contest_id)):
        es = client_learner.get(
            f"/api/reejudge/v1/problems/{prob.id}/editor-state/?contest_id={cid}"
        )
        assert es.status_code == 200, f"Expected 200 for exam problem {prob.id}, got {es.data}"
        assert es.json()["default_source_origin"] == "EMPTY"

        samples = client_learner.get(f"/api/reejudge/v1/problems/{prob.id}/samples/")
        assert samples.status_code == 200

        by_key = client_learner.get(
            f"/api/reejudge/v1/problems/by-usage-key/?usage_key={quote(prob.usage_key, safe='')}"
        )
        assert by_key.status_code == 200

    # Learner can submit during Midterm Exam and view that new submission immediately.
    new_sub_resp = client_learner.post(
        f"/api/reejudge/v1/problems/{p_midterm.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() { return 42; }\n"},
        format="json",
    )
    assert new_sub_resp.status_code == 202
    new_sub_id = new_sub_resp.json()["submission_id"]

    detail_new = client_learner.get(f"/api/reejudge/v1/submissions/{new_sub_id}/")
    assert detail_new.status_code == 200

    midterm_history = client_learner.get(
        f"/api/reejudge/v1/problems/{p_midterm.id}/submissions/"
    ).json()["results"]
    midterm_ids = [item["submission_id"] for item in midterm_history]
    assert new_sub_id in midterm_ids
    assert sub_midterm_pre_exam.id not in midterm_ids

    course_history = client_learner.get(
        f"/api/reejudge/v1/courses/{course_id}/my-submissions/"
    ).json()["results"]
    course_ids = [item["submission_id"] for item in course_history]
    assert new_sub_id in course_ids
    assert sub_practice_old.id not in course_ids
    assert sub_midterm_pre_exam.id not in course_ids

    # Pre-exam submission on Midterm and old submission on Practice remain locked.
    for locked_sub in (sub_practice_old, sub_midterm_pre_exam):
        resp = client_learner.get(f"/api/reejudge/v1/submissions/{locked_sub.id}/")
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "EXAM_SUBMISSION_LOCKED"

    # Non-exam practice unit sharing the same bank problem remains 403 EXAM_BANK_LOCKED.
    for practice_url in (
        f"/api/reejudge/v1/problems/{p_practice.id}/editor-state/",
        f"/api/reejudge/v1/problems/{p_practice.id}/samples/",
        f"/api/reejudge/v1/problems/by-usage-key/?usage_key={quote(p_practice.usage_key, safe='')}",
    ):
        resp = client_learner.get(practice_url)
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "EXAM_BANK_LOCKED"


@pytest.mark.django_db
def test_strict_tab_focus_strikes_dedupe_auto_finish_and_admin_listing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = InMemoryStreamsBroker()
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.submission_service.RedisStreamsBrokerClient",
        lambda: broker,
    )

    staff = User.objects.create_user(username="staff_tab", password="pw", is_staff=True)
    learner = User.objects.create_user(username="learner_tab", password="pw", is_staff=False)
    course_id = "course-v1:Test+TAB101+2026_1"

    p_exam, _ = _create_linked_problem(course_id=course_id, slug="tab-exam-prob")
    p_other, _ = _create_linked_problem(course_id=course_id, slug="tab-other-prob")

    client_staff = APIClient()
    client_staff.force_authenticate(user=staff)
    client_learner = APIClient()
    client_learner.force_authenticate(user=learner)

    now = utc_now()

    # strict_tab_focus requires isolate_exam_session=True.
    bad_strict = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "Invalid Strict",
            "style": ScoringStyle.ICPC.value,
            "start_time": (now - timedelta(minutes=10)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
            "enforce_exam_window": True,
            "isolate_exam_session": False,
            "strict_tab_focus": True,
            "problems": [{"problem_id": p_exam.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert bad_strict.status_code == 400

    # Valid strict_tab_focus exam auto-defaults allow_custom_run_override to True.
    created = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "Strict Exam",
            "style": ScoringStyle.ICPC.value,
            "start_time": (now - timedelta(minutes=10)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
            "enforce_exam_window": True,
            "isolate_exam_session": True,
            "strict_tab_focus": True,
            "max_tab_switches": 2,
            "tab_switch_grace_seconds": 5,
            "problems": [{"problem_id": p_exam.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert created.status_code == 201
    body = created.json()
    assert body["strict_tab_focus"] is True
    assert body["max_tab_switches"] == 2
    assert body["tab_switch_grace_seconds"] == 5
    assert body["allow_custom_run_override"] is True
    contest_id = body["id"]

    # Learner enters exam -> active session exposes strict tab focus config.
    assert (
        client_learner.get(f"/api/reejudge/v1/problems/{p_exam.id}/editor-state/").status_code
        == 200
    )
    active = client_learner.get("/api/reejudge/v1/exam-sessions/active/").json()["active_session"]
    assert active["strict_tab_focus"] is True
    assert active["max_tab_switches"] == 2
    assert active["tab_violation_count"] == 0
    assert active["remaining_tab_switches"] == 2

    # First tab violation increments count to 1.
    t0 = now
    monkeypatch.setattr(
        "reejudge.modules.contests.services.contest_service.utc_now",
        lambda: t0,
    )
    v1 = client_learner.post(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest_id}/exam-session/tab-violation/"
    )
    assert v1.status_code == 200
    assert v1.json()["violation_recorded"] is True
    assert v1.json()["tab_violation_count"] == 1
    assert v1.json()["remaining_tab_switches"] == 1
    assert v1.json()["auto_finished"] is False
    assert v1.json()["finished_at"] is None

    # Immediate duplicate within 2 seconds is deduplicated (does NOT double count).
    monkeypatch.setattr(
        "reejudge.modules.contests.services.contest_service.utc_now",
        lambda: t0 + timedelta(seconds=1),
    )
    v_dup = client_learner.post(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest_id}/exam-session/tab-violation/"
    )
    assert v_dup.status_code == 200
    assert v_dup.json()["violation_recorded"] is False
    assert v_dup.json()["tab_violation_count"] == 1
    assert v_dup.json()["auto_finished"] is False

    # Second violation after > 2 seconds hits max_tab_switches=2 -> auto-finishes exam!
    monkeypatch.setattr(
        "reejudge.modules.contests.services.contest_service.utc_now",
        lambda: t0 + timedelta(seconds=10),
    )
    v2 = client_learner.post(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest_id}/exam-session/tab-violation/"
    )
    assert v2.status_code == 200
    assert v2.json()["violation_recorded"] is True
    assert v2.json()["tab_violation_count"] == 2
    assert v2.json()["remaining_tab_switches"] == 0
    assert v2.json()["auto_finished"] is True
    assert v2.json()["finish_reason"] == "TAB_VIOLATION"
    assert v2.json()["finished_at"] is not None

    # After auto-finish: 409 lock on other problems is released, exam submit is 403 CONTEST_ENDED.
    assert (
        client_learner.get(f"/api/reejudge/v1/problems/{p_other.id}/editor-state/").status_code
        == 200
    )
    sub_after = client_learner.post(
        f"/api/reejudge/v1/problems/{p_exam.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() {}\n"},
        format="json",
    )
    assert sub_after.status_code == 403
    assert sub_after.json()["error"]["code"] == "CONTEST_ENDED"

    # Admin exam-sessions endpoint exposes learner username, violation count, and finish_reason.
    admin_sessions = client_staff.get(
        f"/api/reejudge/v1/admin/contests/{contest_id}/exam-sessions/"
    )
    assert admin_sessions.status_code == 200
    rows = admin_sessions.json()["results"]
    assert len(rows) == 1
    assert rows[0]["username"] == "learner_tab"
    assert rows[0]["tab_violation_count"] == 2
    assert rows[0]["finish_reason"] == "TAB_VIOLATION"

    # Staff cannot trigger learner tab-violation endpoint.
    staff_v = client_staff.post(
        f"/api/reejudge/v1/courses/{course_id}/contests/{contest_id}/exam-session/tab-violation/"
    )
    assert staff_v.status_code == 400

    # Staff release resets violation count and lets learner re-enter.
    rel = client_staff.post(
        f"/api/reejudge/v1/admin/contests/{contest_id}/exam-sessions/{learner.id}/release/"
    )
    assert rel.status_code == 200
    assert rel.json()["released"] is True
    assert (
        client_learner.post(
            f"/api/reejudge/v1/problems/{p_exam.id}/submissions/",
            {"language": "CPP20", "source_code": "int main() {}\n"},
            format="json",
        ).status_code
        == 202
    )


@pytest.mark.django_db
def test_contest_custom_run_override_for_batch_functional_interactive_and_output_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = InMemoryStreamsBroker()
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.custom_run_service.RedisStreamsBrokerClient",
        lambda: broker,
    )

    staff = User.objects.create_user(username="staff_cr_ov", password="pw", is_staff=True)
    learner = User.objects.create_user(username="learner_cr_ov", password="pw", is_staff=False)
    course_id = "course-v1:Test+CROV101+2026_1"

    p_batch, _ = _create_linked_problem(course_id=course_id, slug="cr-ov-batch")
    p_interactive, _ = _create_linked_problem(course_id=course_id, slug="cr-ov-interactive")
    p_output_only, _ = _create_linked_problem(course_id=course_id, slug="cr-ov-output-only")

    # Disable custom run on all three problems initially; configure grading types.
    p_batch.allow_custom_run = False
    p_batch.save(update_fields=["allow_custom_run"])

    p_interactive.allow_custom_run = False
    p_interactive.save(update_fields=["allow_custom_run"])
    p_interactive.bank_problem.grading_type = ProblemGradingType.INTERACTIVE.value
    p_interactive.bank_problem.save(update_fields=["grading_type"])

    p_output_only.allow_custom_run = True
    p_output_only.save(update_fields=["allow_custom_run"])
    p_output_only.bank_problem.grading_type = ProblemGradingType.OUTPUT_ONLY.value
    p_output_only.bank_problem.save(update_fields=["grading_type"])

    client_staff = APIClient()
    client_staff.force_authenticate(user=staff)
    client_learner = APIClient()
    client_learner.force_authenticate(user=learner)

    now = utc_now()
    created = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "Strict Exam With Auto Custom Run",
            "style": ScoringStyle.IOI.value,
            "start_time": (now - timedelta(minutes=10)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
            "enforce_exam_window": True,
            "isolate_exam_session": True,
            "strict_tab_focus": True,
            "problems": [
                {"problem_id": p_batch.id, "alias": "A", "sort_order": 0},
                {"problem_id": p_interactive.id, "alias": "B", "sort_order": 1},
                {"problem_id": p_output_only.id, "alias": "C", "sort_order": 2},
            ],
        },
        format="json",
    )
    assert created.status_code == 201
    contest_data = created.json()
    assert contest_data["allow_custom_run_override"] is True
    contest_id = contest_data["id"]

    # Contest problem items report grading_type and per-problem allow_custom_run.
    by_alias = {item["alias"]: item for item in contest_data["problems"]}
    assert by_alias["A"]["allow_custom_run"] is False
    assert by_alias["B"]["grading_type"] == ProblemGradingType.INTERACTIVE.value
    assert by_alias["C"]["grading_type"] == ProblemGradingType.OUTPUT_ONLY.value

    # BATCH and INTERACTIVE inherit contest allow_custom_run_override=True.
    for prob in (p_batch, p_interactive):
        es = client_learner.get(
            f"/api/reejudge/v1/problems/{prob.id}/editor-state/?contest_id={contest_id}"
        )
        assert es.status_code == 200
        assert es.json()["allow_custom_run"] is True

        cr = client_learner.post(
            f"/api/reejudge/v1/problems/{prob.id}/custom-runs/",
            {
                "language": "CPP20",
                "source_code": "int main() { return 0; }\n",
                "custom_input": "1 2\n",
                "contest_id": contest_id,
            },
            format="json",
        )
        assert cr.status_code == 202

    # OUTPUT_ONLY always reports allow_custom_run=False and rejects custom runs.
    es_oo = client_learner.get(
        f"/api/reejudge/v1/problems/{p_output_only.id}/editor-state/?contest_id={contest_id}"
    )
    assert es_oo.status_code == 200
    assert es_oo.json()["allow_custom_run"] is False

    cr_oo = client_learner.post(
        f"/api/reejudge/v1/problems/{p_output_only.id}/custom-runs/",
        {
            "language": "CPP20",
            "source_code": "123\n",
            "custom_input": "",
            "contest_id": contest_id,
        },
        format="json",
    )
    assert cr_oo.status_code == 403
