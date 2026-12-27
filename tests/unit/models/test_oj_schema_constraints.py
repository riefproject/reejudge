from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.apps import apps
from django.db import IntegrityError, transaction
from django.db.models import ForeignKey, ProtectedError

from reejudge.core.enums import LanguageCode
from reejudge.core.helpers import utc_now
from reejudge.models import (
    Contest,
    ContestProblem,
    CustomRun,
    GradingRun,
    GradingTelemetry,
    ProblemConfig,
    Submission,
    SubmissionSource,
    TestcaseBundle,
    UserProblemScore,
)


def test_all_ten_models_use_oj_table_prefix_and_no_auth_user_fk() -> None:
    app_models = list(apps.get_app_config("reejudge").get_models())
    expected_tables = {
        "oj_bank_problem",
        "oj_bank_problem_asset",
        "oj_problem_config",
        "oj_testcase_bundle",
        "oj_submission",
        "oj_submission_read_model",
        "oj_submission_source",
        "oj_custom_run",
        "oj_grading_run",
        "oj_grading_telemetry",
        "oj_user_problem_score",
        "oj_contest",
        "oj_contest_problem",
        "oj_contest_virtual_session",
        "oj_contest_exam_session",
        "oj_contest_clarification",
    }
    actual_tables = {m._meta.db_table for m in app_models}
    assert actual_tables == expected_tables

    for model in app_models:
        for field in model._meta.get_fields():
            if isinstance(field, ForeignKey):
                assert field.related_model._meta.db_table != "auth_user"


@pytest.mark.django_db
def test_bundle_protect_and_cascade_relations() -> None:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@p1",
        course_id="course-v1:Org+CS101+2026",
        slug="a-plus-b",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="a" * 64,
        storage_path="reejudge/bundles/1/" + ("a" * 64) + ".zip",
        archive_size_bytes=1024,
        file_count=4,
        manifest_json={"schema_version": 1, "test_groups": []},
        uploaded_by_user_id=1,
    )
    submission = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=42,
        language=LanguageCode.CPP20.value,
    )
    SubmissionSource.objects.create(
        submission=submission,
        source_code="int main() { return 0; }",
        source_size_bytes=24,
        source_sha256="b" * 64,
    )
    run = GradingRun.objects.create(
        job_id=str(uuid.uuid4()),
        submission=submission,
        bundle=bundle,
        run_no=1,
    )
    GradingTelemetry.objects.create(
        grading_run=run,
        enqueued_at_ms=1000,
        picked_up_at_ms=1010,
        compile_ms=120,
        execution_ms=45,
        worker_finished_at_ms=1190,
        persisted_at_ms=1205,
        worker_id="worker-1",
        pch_used=True,
    )

    with pytest.raises(ProtectedError):
        bundle.delete()

    submission.delete()
    assert SubmissionSource.objects.count() == 0
    assert GradingTelemetry.objects.count() == 0
    assert GradingRun.objects.count() == 0


@pytest.mark.django_db
def test_unique_constraints_enforced() -> None:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@u1",
        course_id="course-v1:Org+CS101+2026",
        slug="unique-test",
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ProblemConfig.objects.create(
            usage_key=problem.usage_key,
            course_id=problem.course_id,
            slug="duplicate-key",
        )

    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="c" * 64,
        storage_path="reejudge/bundles/1/c.zip",
        archive_size_bytes=512,
        file_count=2,
        manifest_json={"schema_version": 1},
        uploaded_by_user_id=1,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        TestcaseBundle.objects.create(
            problem=problem,
            sha256="c" * 64,
            storage_path="reejudge/bundles/1/c2.zip",
            archive_size_bytes=512,
            file_count=2,
            manifest_json={"schema_version": 1},
            uploaded_by_user_id=1,
        )

    shared_job_id = str(uuid.uuid4())
    submission = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=10,
        language=LanguageCode.PY312.value,
    )
    GradingRun.objects.create(
        job_id=shared_job_id,
        submission=submission,
        bundle=bundle,
        run_no=1,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        GradingRun.objects.create(
            job_id=shared_job_id,
            submission=submission,
            bundle=bundle,
            run_no=2,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        GradingRun.objects.create(
            job_id=str(uuid.uuid4()),
            submission=submission,
            bundle=bundle,
            run_no=1,
        )

    crun_job_id = str(uuid.uuid4())
    CustomRun.objects.create(
        job_id=crun_job_id,
        problem=problem,
        user_id=10,
        language=LanguageCode.PY312.value,
        source_code="print(1)",
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        CustomRun.objects.create(
            job_id=crun_job_id,
            problem=problem,
            user_id=10,
            language=LanguageCode.PY312.value,
            source_code="print(2)",
        )

    UserProblemScore.objects.create(problem=problem, user_id=10)
    with pytest.raises(IntegrityError), transaction.atomic():
        UserProblemScore.objects.create(problem=problem, user_id=10)

    now = utc_now()
    contest = Contest.objects.create(
        course_id=problem.course_id,
        title="Midterm",
        start_time=now,
        end_time=now + timedelta(hours=2),
    )
    ContestProblem.objects.create(contest=contest, problem=problem, alias="A", sort_order=1)
    problem2 = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@u2",
        course_id=problem.course_id,
        slug="unique-test-2",
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ContestProblem.objects.create(contest=contest, problem=problem2, alias="A", sort_order=2)
