from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from reejudge.core.enums import (
    GradingStatus,
    JobPriority,
    LanguageCode,
    ShowCorrectness,
    Verdict,
)
from reejudge.core.errors.exceptions import PermissionDeniedError, ResourceNotFoundError
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.dtos import AdminSubmissionFilterDTO
from reejudge.modules.submissions.repositories import (
    CustomRunRepository,
    SubmissionReadModelRepository,
    SubmissionRepository,
)
from reejudge.modules.submissions.services import (
    StatusPollingService,
    SubmissionQueryService,
)


class FakeStatusBroker:
    def __init__(self) -> None:
        self.running_jobs: set[str] = set()

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = 300,
    ) -> bool:
        return True

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        return None

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        return "1700000000000-0"

    def get_running_status(self, job_id: str) -> str | None:
        return GradingStatus.RUNNING.value if job_id in self.running_jobs else None

    def invalidate_scoreboard(self, contest_id: int) -> None:
        return None


def _seed_graded_submission(
    *,
    show_correctness: str,
    due_offset_hours: int | None = None,
) -> tuple[ProblemConfig, int, int, str]:
    due = utc_now() + timedelta(hours=due_offset_hours) if due_offset_hours is not None else None
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:Org+CS101+2026+type@reejudge+block@poll_{ProblemConfig.objects.count()}",
        course_id="course-v1:Org+CS101+2026",
        slug="poll-prob",
        show_correctness=show_correctness,
        due_date=due,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="e" * 64,
        storage_path="reejudge/bundles/1/e.zip",
        archive_size_bytes=256,
        file_count=3,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    job_id = f"99999999-9999-9999-9999-00000000000{ProblemConfig.objects.count()}"
    out = SubmissionRepository().create_official_submission_with_run(
        problem_id=problem.id,
        course_id=problem.course_id,
        user_id=50,
        language=LanguageCode.CPP20.value,
        source_code="int main(){return 0;}",
        source_size_bytes=21,
        source_sha256="f" * 64,
        bundle_id=bundle.id,
        job_id=job_id,
        priority=JobPriority.NORMAL.value,
        is_late=False,
        is_staff_submission=False,
        submitted_at=utc_now(),
    )
    return problem, out.submission_id, out.grading_run_id, job_id


@pytest.mark.django_db
def test_polling_running_overlay_and_ownership_guard() -> None:
    problem, sub_id, run_id, job_id = _seed_graded_submission(
        show_correctness=ShowCorrectness.ALWAYS.value
    )
    SubmissionRepository().mark_run_queued_if_pending(run_id, "1700000-0")

    broker = FakeStatusBroker()
    service = StatusPollingService(broker=broker)

    queued = service.get_submission_status(sub_id, actor_user_id=50, is_staff=False)
    assert queued.status == GradingStatus.QUEUED.value

    broker.running_jobs.add(job_id)
    running = service.get_submission_status(sub_id, actor_user_id=50, is_staff=False)
    assert running.status == GradingStatus.RUNNING.value

    with pytest.raises(PermissionDeniedError):
        service.get_submission_status(sub_id, actor_user_id=999, is_staff=False)

    crun = CustomRunRepository().create_custom_run(
        job_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        problem_id=problem.id,
        user_id=50,
        language=LanguageCode.PY312.value,
        source_code="print(1)",
        custom_input="",
    )
    CustomRunRepository().mark_queued_if_pending(crun.custom_run_id, "1700000-1")
    broker.running_jobs.add(crun.job_id)

    crun_running = service.get_custom_run_status(
        crun.custom_run_id,
        actor_user_id=50,
        is_staff=False,
    )
    assert crun_running.status == GradingStatus.RUNNING.value

    with pytest.raises(PermissionDeniedError):
        service.get_custom_run_status(crun.custom_run_id, actor_user_id=999, is_staff=False)

    with pytest.raises(PermissionDeniedError):
        service.delete_custom_run(crun.custom_run_id, actor_user_id=999, is_staff=False)
    assert CustomRunRepository().get_by_id(crun.custom_run_id) is not None

    service.delete_custom_run(crun.custom_run_id, actor_user_id=50, is_staff=False)
    assert CustomRunRepository().get_by_id(crun.custom_run_id) is None
    with pytest.raises(ResourceNotFoundError):
        service.get_custom_run_status(crun.custom_run_id, actor_user_id=50, is_staff=False)


@pytest.mark.django_db
def test_polling_and_history_respect_show_correctness_and_staff_bypass() -> None:
    problem, sub_id, run_id, _ = _seed_graded_submission(
        show_correctness=ShowCorrectness.PAST_DUE.value,
        due_offset_hours=2,
    )
    GradingRun.objects.filter(id=run_id).update(
        status=GradingStatus.GRADED.value,
        verdict=Verdict.AC.value,
        raw_score=100.0,
        max_time_ms=35,
        max_memory_kb=4096,
        details_json={"subtask_results": [{"subtask_id": 1, "score": 100.0}]},
    )
    SubmissionReadModelRepository().backfill_for_course(problem.course_id)

    poll_service = StatusPollingService(broker=FakeStatusBroker())
    learner_view = poll_service.get_submission_status(sub_id, actor_user_id=50, is_staff=False)
    assert learner_view.is_masked is True
    assert learner_view.verdict == "HIDDEN"
    assert learner_view.raw_score is None
    assert learner_view.details_json is None

    staff_view = poll_service.get_submission_status(sub_id, actor_user_id=1, is_staff=True)
    assert staff_view.is_masked is False
    assert staff_view.verdict == Verdict.AC.value
    assert staff_view.raw_score == 100.0
    assert staff_view.details_json is not None

    query_service = SubmissionQueryService()
    learner_hist = query_service.list_problem_submissions_for_user(
        problem.id,
        user_id=50,
        is_staff=False,
    )
    assert len(learner_hist) == 1
    assert learner_hist[0].verdict == "HIDDEN"
    assert learner_hist[0].raw_score is None

    admin_hist = query_service.list_course_submissions_for_admin(
        problem.course_id,
        AdminSubmissionFilterDTO(
            problem_id=problem.id,
            verdict=Verdict.AC.value,
            include_source=True,
        ),
    )
    assert len(admin_hist) == 1
    assert admin_hist[0].verdict == Verdict.AC.value
    assert admin_hist[0].source_code == "int main(){return 0;}"
