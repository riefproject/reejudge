from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.core.enums import (
    GradeSyncStatus,
    GradingStatus,
    LanguageCode,
    ScoringStyle,
    Verdict,
)
from reejudge.core.errors.exceptions import HostCapabilityUnavailableError
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.host_registry import (
    HostCapabilitiesDTO,
    get_course_access_adapter,
    get_host_capabilities,
    get_user_identity_adapter,
    reset_host_registry,
)
from reejudge.edx_bridge.access_adapter import OpenEdxCourseAccessAdapter
from reejudge.edx_bridge.bootstrap import configure_openedx_host_adapters
from reejudge.edx_bridge.grade_publisher import OpenEdxGradePublisher
from reejudge.edx_bridge.identity_adapter import OpenEdxUserIdentityAdapter
from reejudge.edx_bridge.problem_directory_store import OpenEdxProblemDirectoryStore
from reejudge.edx_bridge.subsection_sync_store import OpenEdxSubsectionSyncStore
from reejudge.management.commands.reejudge_consume_results import _resolve_grade_publisher
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.contests.dtos.contest_dto import CreateContestInputDTO
from reejudge.modules.contests.interfaces import (
    get_subsection_sync_store,
    register_subsection_sync_store,
)
from reejudge.modules.contests.services import ContestService
from reejudge.modules.grading.dtos.grading_result_dto import GradeSyncPlanDTO
from reejudge.modules.grading.interfaces import (
    GradeSyncTargetNotFoundError,
    InMemoryGradePublisher,
    NoOpGradePublisher,
    get_grade_publisher,
    register_grade_publisher,
)
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.grading.services import GradeSyncService
from reejudge.modules.problems.interfaces import (
    get_problem_directory_store,
    register_problem_directory_store,
)
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.models import Submission


@pytest.mark.django_db
def test_problem_directory_sync_returns_noop_when_store_is_none() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(
        username="standalone_staff", password="pw", is_staff=True
    )
    course_id = "community:algo-101"

    orig_store = get_problem_directory_store()
    register_problem_directory_store(None)
    try:
        client = APIClient()
        client.force_authenticate(user=staff)
        resp = client.post(f"/api/reejudge/v1/admin/courses/{course_id}/problems/sync/")
        assert resp.status_code == 200
        assert resp.data["synced_count"] == 0
        assert resp.data["created_count"] == 0
        assert resp.data["updated_count"] == 0
    finally:
        register_problem_directory_store(orig_store)


@pytest.mark.django_db
def test_grade_sync_service_marks_na_when_grade_publisher_is_none() -> None:
    problem = ProblemConfig.objects.create(
        usage_key="standalone:p1",
        course_id="community:algo-101",
        slug="standalone-p1",
        title="Standalone P1",
    )
    bundle = TestcaseBundle.objects.create(
        bank_problem=problem.bank_problem,
        sha256="a" * 64,
        storage_path="bundles/p1/test.zip",
        archive_size_bytes=128,
        file_count=2,
        manifest_json={},
        uploaded_by_user_id=1,
    )
    submission = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=1,
        language=LanguageCode.CPP20.value,
    )
    run = GradingRun.objects.create(
        submission=submission,
        bundle=bundle,
        job_id="job-standalone-1",
        run_no=1,
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
    )

    service = GradeSyncService(grade_publisher=None)
    plan = GradeSyncPlanDTO(
        grading_run_id=run.id,
        submission_id=submission.id,
        problem_id=problem.id,
        user_id=1,
        course_id=problem.course_id,
        usage_key=problem.usage_key,
        effective_score=100.0,
        max_score=100.0,
        should_emit_completion=True,
    )
    assert service.sync_grade(plan) is True
    run.refresh_from_db()
    assert run.grade_sync_status == GradeSyncStatus.NA.value

    class _MissingTargetPublisher:
        def publish_score(self, payload: object) -> None:
            del payload
            raise GradeSyncTargetNotFoundError("block deleted")

        def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None:
            del user_id, course_id, usage_key

    run.grade_sync_status = GradeSyncStatus.FAILED.value
    run.save(update_fields=["grade_sync_status"])
    missing_service = GradeSyncService(grade_publisher=_MissingTargetPublisher())
    assert missing_service.sync_grade(plan) is True
    run.refresh_from_db()
    assert run.grade_sync_status == GradeSyncStatus.NA.value

    failing_pub = InMemoryGradePublisher()
    failing_pub.fail_next_publish_count = 1
    failing_service = GradeSyncService(grade_publisher=failing_pub)
    assert failing_service.sync_grade(plan) is False
    run.refresh_from_db()
    assert run.grade_sync_status == GradeSyncStatus.FAILED.value

    noop = NoOpGradePublisher()
    noop.publish_score(
        # Smoke-check NoOpGradePublisher contract
        type("Payload", (), {})()  # type: ignore[arg-type]
    )
    noop.emit_completion(1, problem.course_id, problem.usage_key)

    orig_pub = get_grade_publisher()
    try:
        register_grade_publisher(None)
        assert _resolve_grade_publisher() is None
        fake_pub = InMemoryGradePublisher()
        register_grade_publisher(fake_pub)
        assert _resolve_grade_publisher() is fake_pub
    finally:
        register_grade_publisher(orig_pub)


@pytest.mark.django_db
def test_contest_standalone_works_and_subsection_binding_requires_capability() -> None:
    now = utc_now()
    service = ContestService(subsection_sync_store=None)

    assert service.list_course_subsections("community:algo-101") == []

    contest = service.create_contest(
        CreateContestInputDTO(
            course_id="community:algo-101",
            title="Standalone Weekly Round",
            style=ScoringStyle.ICPC.value,
            start_time=now,
            end_time=now + timedelta(hours=2),
        )
    )
    assert contest.bound_subsection_usage_key is None

    with pytest.raises(HostCapabilityUnavailableError) as exc_info:
        service.create_contest(
            CreateContestInputDTO(
                course_id="community:algo-101",
                title="Bound Exam",
                style=ScoringStyle.IOI.value,
                start_time=now,
                end_time=now + timedelta(hours=2),
                bound_subsection_usage_key="block-v1:ORG+C+1+type@sequential+block@s1",
            )
        )
    assert exc_info.value.http_status == 501


def test_configure_openedx_host_adapters_wires_all_ports() -> None:
    orig_pub = get_grade_publisher()
    orig_dir = get_problem_directory_store()
    orig_sub = get_subsection_sync_store()
    try:
        reset_host_registry()
        register_grade_publisher(None)
        register_problem_directory_store(None)
        register_subsection_sync_store(None)

        configure_openedx_host_adapters()

        assert isinstance(get_course_access_adapter(), OpenEdxCourseAccessAdapter)
        assert isinstance(get_user_identity_adapter(), OpenEdxUserIdentityAdapter)
        assert isinstance(get_grade_publisher(), OpenEdxGradePublisher)
        assert isinstance(get_problem_directory_store(), OpenEdxProblemDirectoryStore)
        assert isinstance(get_subsection_sync_store(), OpenEdxSubsectionSyncStore)
        assert get_host_capabilities() == HostCapabilitiesDTO(
            host_name="openedx",
            supports_gradebook_sync=True,
            supports_problem_directory_sync=True,
            supports_subsection_sync=True,
            supports_exam_focus_lock=True,
        )
    finally:
        reset_host_registry()
        register_grade_publisher(orig_pub)
        register_problem_directory_store(orig_dir)
        register_subsection_sync_store(orig_sub)
