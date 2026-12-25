from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.core.enums import GradingStatus, LanguageCode, ShowCorrectness, TriggerKind, Verdict
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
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

    # 3) Starter code configured -> STARTER_CODE.
    spec = problem.effective_grading_spec
    spec.starter_code = {
        "CPP20": "// cpp starter\n",
        "PY312": "# py starter\n",
    }
    spec.save(update_fields=["starter_code"])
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
