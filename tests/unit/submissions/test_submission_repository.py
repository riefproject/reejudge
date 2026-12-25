from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import transaction

from reejudge.core.enums import GradingStatus, JobPriority, LanguageCode, Verdict
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.models import CustomRun
from reejudge.modules.submissions.repositories import (
    CustomRunRepository,
    SubmissionRepository,
)


def _create_problem_and_bundle() -> tuple[ProblemConfig, TestcaseBundle]:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@sub_repo",
        course_id="course-v1:Org+CS101+2026",
        slug="sub-repo",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="b" * 64,
        storage_path="reejudge/bundles/1/b.zip",
        archive_size_bytes=512,
        file_count=3,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    spec = problem.effective_grading_spec
    spec.active_bundle = bundle
    spec.save(update_fields=["active_bundle"])
    return problem, bundle


@pytest.mark.django_db
def test_guarded_queued_update_does_not_overwrite_graded_and_counts_in_flight() -> None:
    problem, bundle = _create_problem_and_bundle()
    repo = SubmissionRepository()
    now = utc_now()

    out = repo.create_official_submission_with_run(
        problem_id=problem.id,
        course_id=problem.course_id,
        user_id=42,
        language=LanguageCode.CPP20.value,
        source_code="int main(){return 0;}",
        source_size_bytes=21,
        source_sha256="c" * 64,
        bundle_id=bundle.id,
        job_id="11111111-1111-1111-1111-111111111111",
        priority=JobPriority.HIGH.value,
        is_late=False,
        is_staff_submission=False,
        submitted_at=now,
    )
    assert repo.count_in_flight_official(problem.id, 42) == 1

    # Simulate a fast worker grading before host executes guarded QUEUED update.
    GradingRun.objects.filter(id=out.grading_run_id).update(
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )
    assert repo.mark_run_queued_if_pending(out.grading_run_id, "1700000-0") == 0
    assert GradingRun.objects.get(id=out.grading_run_id).status == GradingStatus.GRADED.value
    assert repo.count_in_flight_official(problem.id, 42) == 0

    rejudge = repo.create_rejudge_run(
        submission_id=out.submission_id,
        bundle_id=bundle.id,
        job_id="22222222-2222-2222-2222-222222222222",
    )
    assert rejudge.run_no == 2
    assert repo.mark_run_queued_if_pending(rejudge.grading_run_id, "1700000-1") == 1
    assert repo.count_in_flight_official(problem.id, 42) == 1

    fetched = repo.get_submission_with_latest_run(out.submission_id, include_source=True)
    assert fetched is not None
    assert fetched.run_no == 2
    assert fetched.source_code == "int main(){return 0;}"

    with transaction.atomic():
        snap = repo.lock_or_create_user_score(problem.id, 42, max_score=100.0)
        assert snap.official_attempt_count == 0


@pytest.mark.django_db
def test_custom_run_guarded_update_and_14_day_cleanup() -> None:
    problem, _ = _create_problem_and_bundle()
    repo = CustomRunRepository()

    old_out = repo.create_custom_run(
        job_id="33333333-3333-3333-3333-333333333333",
        problem_id=problem.id,
        user_id=7,
        language=LanguageCode.PY312.value,
        source_code="print(1)",
        custom_input="",
    )
    fresh_out = repo.create_custom_run(
        job_id="44444444-4444-4444-4444-444444444444",
        problem_id=problem.id,
        user_id=7,
        language=LanguageCode.PY312.value,
        source_code="print(2)",
        custom_input="",
    )

    assert repo.mark_queued_if_pending(fresh_out.custom_run_id, "1700000-2") == 1
    assert repo.mark_queued_if_pending(fresh_out.custom_run_id, "1700000-3") == 0

    now = utc_now()
    CustomRun.objects.filter(id=old_out.custom_run_id).update(created_at=now - timedelta(days=15))

    deleted = repo.delete_older_than(now - timedelta(days=14))
    assert deleted == 1
    assert repo.get_by_id(old_out.custom_run_id) is None
    assert repo.get_by_id(fresh_out.custom_run_id) is not None
