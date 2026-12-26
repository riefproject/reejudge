from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import GradingStatus, Verdict
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.grading.dtos import GradingResultMessageDTO, TelemetryPayloadDTO
from reejudge.modules.grading.interfaces import InMemoryGradePublisher
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.grading.processors.grading_result_processor import GradingResultProcessor
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.models import Submission, SubmissionReadModel, SubmissionSource
from reejudge.modules.submissions.repositories import SubmissionRepository

COURSE_ID = "course-v1:Polban+ASD1+2027"


@pytest.mark.django_db
def test_submission_read_model_lifecycle_filters_and_metadata_sync() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="staff_rm", password="pw", is_staff=True)
    alice = user_model.objects.create_user(username="alice_jtk", password="pw", is_staff=False)
    bob = user_model.objects.create_user(username="bob_trm", password="pw", is_staff=False)

    p1 = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+ASD1+2027+type@reejudge+block@p1",
        course_id=COURSE_ID,
        slug="durasi-video",
        title="Lab 1 - Durasi Video",
        chapter="Modul 1: Pengenalan",
        subchapter="Praktikum 1: IO Dasar",
    )
    bundle = TestcaseBundle.objects.create(
        problem=p1,
        sha256="a" * 64,
        storage_path="bundles/p1.zip",
        archive_size_bytes=256,
        file_count=2,
        manifest_json={"test_groups": []},
        uploaded_by_user_id=staff.id,
    )
    bank = p1.bank_problem
    bank.active_bundle = bundle
    bank.save(update_fields=["active_bundle"])

    repo = SubmissionRepository()
    s1 = repo.create_official_submission_with_run(
        problem_id=p1.id,
        course_id=COURSE_ID,
        user_id=alice.id,
        language="CPP20",
        source_code="int main(){return 0;}",
        source_size_bytes=21,
        source_sha256="1" * 64,
        bundle_id=bundle.id,
        job_id="job-rm-1",
        priority="HIGH",
        is_late=False,
        is_staff_submission=False,
        submitted_at=utc_now(),
    )
    s2 = repo.create_official_submission_with_run(
        problem_id=p1.id,
        course_id=COURSE_ID,
        user_id=bob.id,
        language="C",
        source_code="int main(){return 1;}",
        source_size_bytes=21,
        source_sha256="2" * 64,
        bundle_id=bundle.id,
        job_id="job-rm-2",
        priority="HIGH",
        is_late=False,
        is_staff_submission=False,
        submitted_at=utc_now(),
    )

    # Read model rows exist immediately on submission creation
    rm1 = SubmissionReadModel.objects.get(submission_id=s1.submission_id)
    assert rm1.username == "alice_jtk"
    assert rm1.problem_title == "Lab 1 - Durasi Video"
    assert rm1.problem_slug == "durasi-video"
    assert rm1.chapter == "Modul 1: Pengenalan"
    assert rm1.subchapter == "Praktikum 1: IO Dasar"
    assert rm1.status == GradingStatus.PENDING_ENQUEUE.value

    # Queueing updates read model status
    repo.mark_run_queued_if_pending(s1.grading_run_id, "1-0")
    rm1.refresh_from_db()
    assert rm1.status == GradingStatus.QUEUED.value

    # GradingResultProcessor updates verdict, score, time, memory in read model
    processor = GradingResultProcessor(
        broker=InMemoryStreamsBroker(),
        grade_publisher=InMemoryGradePublisher(),
    )
    processor.process_message(
        GradingResultMessageDTO(
            schema_version=1,
            job_id="job-rm-1",
            idempotency_key="job-rm-1",
            job_kind="SUBMIT",
            submission_id=s1.submission_id,
            grading_run_id=s1.grading_run_id,
            custom_run_id=None,
            bundle_id=bundle.id,
            status=GradingStatus.GRADED.value,
            verdict=Verdict.AC.value,
            raw_score=100.0,
            max_time_ms=12,
            max_memory_kb=1024,
            details={"subtask_results": []},
            custom_run_result=None,
            checker_verification_result=None,
            telemetry=TelemetryPayloadDTO(
                enqueued_at_ms=1000,
                picked_up_at_ms=1010,
                compile_ms=15,
                execution_ms=12,
                worker_finished_at_ms=1050,
                worker_id="w1",
                pch_used=True,
            ),
        )
    )
    rm1.refresh_from_db()
    assert rm1.status == GradingStatus.GRADED.value
    assert rm1.verdict == Verdict.AC.value
    assert rm1.raw_score == 100.0

    # Admin API filters by username, title, chapter, slug, course and returns total_count
    staff_client = APIClient()
    staff_client.force_authenticate(user=staff)

    resp = staff_client.get(
        f"/api/reejudge/v1/admin/courses/{COURSE_ID}/submissions/",
        {
            "username": "alice",
            "title": "Durasi",
            "chapter": "Pengenalan",
            "slug": "durasi-video",
            "course": "ASD1",
            "include_source": "true",
        },
    )
    assert resp.status_code == 200
    assert resp.data["total_count"] == 1
    assert len(resp.data["results"]) == 1
    row = resp.data["results"][0]
    assert row["submission_id"] == s1.submission_id
    assert row["username"] == "alice_jtk"
    assert row["problem_title"] == "Lab 1 - Durasi Video"
    assert row["problem_slug"] == "durasi-video"
    assert row["chapter"] == "Modul 1: Pengenalan"
    assert row["verdict"] == Verdict.AC.value
    assert row["source_code"] == "int main(){return 0;}"

    # Unified ?search= matches text columns and numeric IDs across oj_submission_read_model
    search_user = staff_client.get(
        f"/api/reejudge/v1/admin/courses/{COURSE_ID}/submissions/",
        {"search": "bob_trm"},
    )
    assert search_user.status_code == 200
    assert search_user.data["total_count"] == 1
    assert search_user.data["results"][0]["submission_id"] == s2.submission_id

    search_lang = staff_client.get(
        f"/api/reejudge/v1/admin/courses/{COURSE_ID}/submissions/",
        {"search": "CPP20"},
    )
    assert search_lang.status_code == 200
    assert [r["submission_id"] for r in search_lang.data["results"]] == [s1.submission_id]

    search_sub_id = staff_client.get(
        f"/api/reejudge/v1/admin/courses/{COURSE_ID}/submissions/",
        {"search": str(s1.submission_id)},
    )
    assert search_sub_id.status_code == 200
    assert s1.submission_id in [r["submission_id"] for r in search_sub_id.data["results"]]

    # Learner My Submissions, per-problem submissions, and detail all return full problem metadata
    learner_client = APIClient()
    learner_client.force_authenticate(user=alice)
    my_subs = learner_client.get(f"/api/reejudge/v1/courses/{COURSE_ID}/my-submissions/")
    assert my_subs.status_code == 200
    assert len(my_subs.data["results"]) == 1
    row = my_subs.data["results"][0]
    assert row["problem_title"] == "Lab 1 - Durasi Video"
    assert row["problem_slug"] == "durasi-video"
    assert row["chapter"] == "Modul 1: Pengenalan"
    assert row["subchapter"] == "Praktikum 1: IO Dasar"

    prob_subs = learner_client.get(f"/api/reejudge/v1/problems/{p1.id}/submissions/")
    assert prob_subs.status_code == 200
    assert prob_subs.data["results"][0]["problem_title"] == "Lab 1 - Durasi Video"
    assert prob_subs.data["results"][0]["subchapter"] == "Praktikum 1: IO Dasar"

    detail_resp = learner_client.get(f"/api/reejudge/v1/submissions/{s1.submission_id}/")
    assert detail_resp.status_code == 200
    assert detail_resp.data["problem_title"] == "Lab 1 - Durasi Video"
    assert detail_resp.data["chapter"] == "Modul 1: Pengenalan"
    assert detail_resp.data["subchapter"] == "Praktikum 1: IO Dasar"
    assert detail_resp.data["source_code"] == "int main(){return 0;}"

    # Admin search & filter by subchapter
    search_subch = staff_client.get(
        f"/api/reejudge/v1/admin/courses/{COURSE_ID}/submissions/",
        {"subchapter": "IO Dasar"},
    )
    assert search_subch.status_code == 200
    assert len(search_subch.data["results"]) == 2
    assert search_subch.data["results"][0]["subchapter"] == "Praktikum 1: IO Dasar"

    # Updating problem title/chapter/subchapter propagates to oj_submission_read_model
    patch_resp = staff_client.patch(
        f"/api/reejudge/v1/admin/problems/{p1.id}/config/",
        data={
            "title": "Lab 1 - Durasi Video v2",
            "chapter": "Modul 1: Revisi",
            "subchapter": "Praktikum 1: Revisi",
        },
        format="json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.data["subchapter"] == "Praktikum 1: Revisi"
    rm1.refresh_from_db()
    assert rm1.problem_title == "Lab 1 - Durasi Video v2"
    assert rm1.chapter == "Modul 1: Revisi"
    assert rm1.subchapter == "Praktikum 1: Revisi"

    # Rejudge resets read model status & clears stale verdict
    repo.create_rejudge_run(submission_id=s1.submission_id, bundle_id=bundle.id, job_id="job-rj-1")
    rm1.refresh_from_db()
    assert rm1.status == GradingStatus.PENDING_ENQUEUE.value
    assert rm1.verdict is None
    assert rm1.raw_score is None
    assert s2.submission_id != s1.submission_id


@pytest.mark.django_db
def test_backfill_command_populates_missing_rows_and_repairs_course_id() -> None:
    user_model = get_user_model()
    learner = user_model.objects.create_user(username="backfill_user", password="pw")

    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+ASD1+2027+type@reejudge+block@bf1",
        course_id=COURSE_ID,
        slug="bf-prob",
        title="Backfill Problem",
        chapter="Modul 9",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="b" * 64,
        storage_path="bundles/bf.zip",
        archive_size_bytes=256,
        file_count=2,
        manifest_json={"test_groups": []},
        uploaded_by_user_id=learner.id,
    )
    sub = Submission.objects.create(
        problem=problem,
        course_id="course-v1:unknown+unknown+unknown",
        user_id=learner.id,
        language="PY312",
    )
    SubmissionSource.objects.create(
        submission=sub,
        source_code="print(1)",
        source_size_bytes=8,
        source_sha256="3" * 64,
    )
    run = GradingRun.objects.create(
        job_id="job-bf-1",
        submission=sub,
        bundle=bundle,
        run_no=1,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    sub.latest_grading_run = run
    sub.save(update_fields=["latest_grading_run"])

    call_command("reejudge_backfill_read_model")

    sub.refresh_from_db()
    assert sub.course_id == COURSE_ID
    rm = SubmissionReadModel.objects.get(submission_id=sub.id)
    assert rm.course_id == COURSE_ID
    assert rm.username == "backfill_user"
    assert rm.problem_title == "Backfill Problem"
    assert rm.chapter == "Modul 9"
    assert rm.verdict == Verdict.AC.value
