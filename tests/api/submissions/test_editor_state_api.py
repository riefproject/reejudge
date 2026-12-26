from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import (
    GradingStatus,
    LanguageCode,
    ProblemGradingType,
    ScoringStyle,
    ShowCorrectness,
    TriggerKind,
    Verdict,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.contests.models import Contest, ContestProblem, ContestVirtualSession
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.models import Submission, SubmissionSource

User = get_user_model()


def _create_submission_with_source(
    *,
    problem: ProblemConfig,
    bundle: TestcaseBundle,
    user_id: int,
    language: str,
    source_code: str,
    submitted_at: object,
    job_id: str,
) -> Submission:
    sub = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=user_id,
        language=language,
        submitted_at=submitted_at,
    )
    SubmissionSource.objects.create(
        submission=sub,
        source_code=source_code,
        source_size_bytes=len(source_code.encode("utf-8")),
        source_sha256="b" * 64,
    )
    run = GradingRun.objects.create(
        job_id=job_id,
        submission=sub,
        bundle=bundle,
        run_no=1,
        trigger_kind=TriggerKind.INITIAL.value,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])
    return sub


@pytest.mark.django_db
def test_editor_state_api_priorities_user_isolation_and_masking() -> None:
    course_id = "course-v1:Polban+CS101+2026"
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@editor_state",
        course_id=course_id,
        slug="editor-state",
        allowed_languages=[LanguageCode.CPP20.value, LanguageCode.PY312.value],
        starter_code={},
        show_correctness=ShowCorrectness.NEVER.value,
    )
    learner_a = User.objects.create_user(username="editor_a", password="pw")
    learner_b = User.objects.create_user(username="editor_b", password="pw")
    outsider = User.objects.create_user(username="editor_out", password="pw")
    outsider.enrolled_course_ids = set()  # type: ignore[attr-defined]

    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="c" * 64,
        storage_path="reejudge/bundles/1/ccc.zip",
        archive_size_bytes=128,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=learner_a.id,
    )

    url = f"/api/reejudge/v1/problems/{problem.id}/editor-state/"
    client = APIClient()

    # 1) Unauthenticated -> 401/403; non-enrolled -> 403; missing problem -> 404.
    unauth = client.get(url)
    assert unauth.status_code in (401, 403)

    client.force_authenticate(user=outsider)
    assert client.get(url).status_code == 403

    client.force_authenticate(user=learner_a)
    assert client.get("/api/reejudge/v1/problems/999999/editor-state/").status_code == 404

    # 2) No submissions & no starter -> EMPTY.
    empty_resp = client.get(url)
    assert empty_resp.status_code == 200
    empty_body = empty_resp.json()
    assert empty_body["default_language"] == "CPP20"
    assert empty_body["default_source_code"] == ""
    assert empty_body["default_source_origin"] == "EMPTY"
    assert empty_body["starter_code"] == {}
    assert empty_body["grading_type"] == ProblemGradingType.BATCH.value
    assert empty_body["has_active_bundle"] is False
    assert empty_body["allow_custom_run"] is True

    # Attach bundle and confirm has_active_bundle reflects it.
    problem.bank_problem.active_bundle = bundle
    problem.bank_problem.save(update_fields=["active_bundle"])
    assert client.get(url).json()["has_active_bundle"] is True

    # 3) Starter code configured -> STARTER_CODE.
    bank = problem.bank_problem
    bank.starter_code = {
        "CPP20": "// cpp starter\n",
        "PY312": "# py starter\n",
    }
    bank.save(update_fields=["starter_code"])
    starter_resp = client.get(url)
    assert starter_resp.status_code == 200
    starter_body = starter_resp.json()
    assert starter_body["default_language"] == "CPP20"
    assert starter_body["default_source_code"] == "// cpp starter\n"
    assert starter_body["default_source_origin"] == "STARTER_CODE"

    # 4) User A submits PY312 then CPP20 -> LAST_SUBMISSION, starter_code intact for reset.
    now = utc_now()
    _create_submission_with_source(
        problem=problem,
        bundle=bundle,
        user_id=learner_a.id,
        language="PY312",
        source_code="print(42)\n",
        submitted_at=now - timedelta(minutes=5),
        job_id="job-es-py-1",
    )
    latest_cpp = _create_submission_with_source(
        problem=problem,
        bundle=bundle,
        user_id=learner_a.id,
        language="CPP20",
        source_code="#include <iostream>\nint main() { std::cout << 42; }\n",
        submitted_at=now,
        job_id="job-es-cpp-2",
    )

    last_resp = client.get(url)
    assert last_resp.status_code == 200
    body = last_resp.json()
    assert body["default_language"] == "CPP20"
    assert body["default_source_code"] == "#include <iostream>\nint main() { std::cout << 42; }\n"
    assert body["default_source_origin"] == "LAST_SUBMISSION"
    assert body["last_submission_id"] == latest_cpp.id
    assert body["initial_code_by_language"]["PY312"]["source_code"] == "print(42)\n"
    assert body["initial_code_by_language"]["PY312"]["origin"] == "LAST_SUBMISSION"
    assert body["starter_code"] == {
        "CPP20": "// cpp starter\n",
        "PY312": "# py starter\n",
    }
    assert "verdict" not in body
    assert "raw_score" not in body

    # 5) User B never sees User A's code.
    client.force_authenticate(user=learner_b)
    b_resp = client.get(url)
    assert b_resp.status_code == 200
    assert b_resp.json()["default_source_origin"] == "STARTER_CODE"
    assert b_resp.json()["default_source_code"] == "// cpp starter\n"
    assert b_resp.json()["last_submission_id"] is None


@pytest.mark.django_db
def test_contest_language_override_enforced_across_editor_submit_and_custom_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = InMemoryStreamsBroker()
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.submission_service.RedisStreamsBrokerClient",
        lambda: broker,
    )
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.custom_run_service.RedisStreamsBrokerClient",
        lambda: broker,
    )

    course_id = "course-v1:Polban+CS303+2026"
    learner = User.objects.create_user(username="contest_lang_user", password="pw")
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS303+2026+type@reejudge+block@override_p1",
        course_id=course_id,
        slug="override-p1",
        allowed_languages=[
            LanguageCode.CPP20.value,
            LanguageCode.PY312.value,
            LanguageCode.JAVA21.value,
        ],
        grading_type=ProblemGradingType.BATCH.value,
        allow_custom_run=True,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="d" * 64,
        storage_path="reejudge/bundles/override/ddd.zip",
        archive_size_bytes=128,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=learner.id,
    )
    problem.bank_problem.active_bundle = bundle
    problem.bank_problem.save(update_fields=["active_bundle"])

    now = utc_now()
    # Active official contest restricts allowed_languages to CPP20 only.
    active_contest = Contest.objects.create(
        course_id=course_id,
        title="Active Override Contest",
        style=ScoringStyle.ICPC.value,
        start_time=now - timedelta(hours=1),
        end_time=now + timedelta(hours=2),
        allowed_languages=[LanguageCode.CPP20.value],
        is_active=True,
    )
    ContestProblem.objects.create(
        contest=active_contest,
        problem=problem,
        alias="A",
        sort_order=0,
    )

    client = APIClient()
    client.force_authenticate(user=learner)

    # 1) Automatic active official contest override on editor-state.
    es_resp = client.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/")
    assert es_resp.status_code == 200
    es_body = es_resp.json()
    assert es_body["allowed_languages"] == ["CPP20"]
    assert es_body["default_language"] == "CPP20"
    assert es_body["grading_type"] == ProblemGradingType.BATCH.value
    assert es_body["has_active_bundle"] is True
    assert es_body["allow_custom_run"] is True

    # 2) Submit with PY312 rejected (400 INVALID_LANGUAGE); CPP20 accepted (202).
    bad_sub = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "PY312", "source_code": "print(1)\n"},
        format="json",
    )
    assert bad_sub.status_code == 400
    assert bad_sub.json()["error"]["code"] == "INVALID_LANGUAGE"

    ok_sub = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() { return 0; }\n"},
        format="json",
    )
    assert ok_sub.status_code == 202

    # 3) Custom run with PY312 rejected; CPP20 accepted (202).
    bad_cr = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/custom-runs/",
        {"language": "PY312", "source_code": "print(1)\n", "custom_input": "1\n"},
        format="json",
    )
    assert bad_cr.status_code == 400
    assert bad_cr.json()["error"]["code"] == "INVALID_LANGUAGE"

    ok_cr = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/custom-runs/",
        {
            "language": "CPP20",
            "source_code": "int main() { return 0; }\n",
            "custom_input": "1\n",
        },
        format="json",
    )
    assert ok_cr.status_code == 202

    # 4) Ended official contest: without virtual session -> falls back to problem languages.
    active_contest.start_time = now - timedelta(hours=5)
    active_contest.end_time = now - timedelta(hours=2)
    active_contest.allowed_languages = [LanguageCode.JAVA21.value]
    active_contest.allow_virtual = True
    active_contest.save(
        update_fields=["start_time", "end_time", "allowed_languages", "allow_virtual"]
    )

    fallback_resp = client.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/")
    assert fallback_resp.status_code == 200
    assert fallback_resp.json()["allowed_languages"] == ["CPP20", "PY312", "JAVA21"]

    # Explicit ?contest_id=<id> applies that contest's override even outside live window.
    explicit_resp = client.get(
        f"/api/reejudge/v1/problems/{problem.id}/editor-state/?contest_id={active_contest.id}"
    )
    assert explicit_resp.status_code == 200
    assert explicit_resp.json()["allowed_languages"] == ["JAVA21"]

    # 5) Active virtual contest session automatically applies contest override without contest_id.
    ContestVirtualSession.objects.create(
        contest=active_contest,
        user_id=learner.id,
        started_at=now - timedelta(minutes=10),
        ends_at=now + timedelta(hours=1),
    )
    virtual_resp = client.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/")
    assert virtual_resp.status_code == 200
    assert virtual_resp.json()["allowed_languages"] == ["JAVA21"]

    virtual_bad_sub = client.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() {}\n"},
        format="json",
    )
    assert virtual_bad_sub.status_code == 400
    assert virtual_bad_sub.json()["error"]["code"] == "INVALID_LANGUAGE"


@pytest.mark.django_db
def test_editor_state_exposes_output_only_and_custom_run_disabled_flags() -> None:
    learner = User.objects.create_user(username="oo_editor_user", password="pw")
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS303+2026+type@reejudge+block@oo_flags",
        course_id="course-v1:Polban+CS303+2026",
        slug="oo-flags",
        grading_type=ProblemGradingType.OUTPUT_ONLY.value,
        allow_custom_run=False,
    )
    client = APIClient()
    client.force_authenticate(user=learner)
    resp = client.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["grading_type"] == ProblemGradingType.OUTPUT_ONLY.value
    assert body["has_active_bundle"] is False
    assert body["allow_custom_run"] is False
