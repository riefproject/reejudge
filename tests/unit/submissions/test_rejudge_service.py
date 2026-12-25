from __future__ import annotations

from typing import Any

import pytest

from reejudge.core.enums import GradingStatus, JobPriority, LanguageCode, TriggerKind
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.grading.models import GradingRun
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.submissions.repositories import SubmissionRepository
from reejudge.modules.submissions.services import RejudgeService


class FakeRejudgeBroker:
    def __init__(self) -> None:
        self.reserve_calls: int = 0
        self.enqueued: list[tuple[JobPriority, dict[str, Any]]] = []

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = 300,
    ) -> bool:
        self.reserve_calls += 1
        return True

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        return None

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        self.enqueued.append((priority, payload))
        return f"1700000000000-{len(self.enqueued)}"

    def get_running_status(self, job_id: str) -> str | None:
        return None

    def invalidate_scoreboard(self, contest_id: int) -> None:
        return None


def _seed_problem_and_submissions() -> tuple[ProblemConfig, list[int]]:
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@rejudge_p",
        course_id="course-v1:Org+CS101+2026",
        slug="rejudge-p",
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256="d" * 64,
        storage_path="reejudge/bundles/1/d.zip",
        archive_size_bytes=256,
        file_count=3,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    spec = problem.effective_grading_spec
    spec.active_bundle = bundle
    spec.save(update_fields=["active_bundle"])

    repo = SubmissionRepository()
    ids: list[int] = []
    for idx in range(1, 3):
        out = repo.create_official_submission_with_run(
            problem_id=problem.id,
            course_id=problem.course_id,
            user_id=100 + idx,
            language=LanguageCode.CPP20.value,
            source_code=f"int main(){{return {idx};}}",
            source_size_bytes=22,
            source_sha256=f"{idx}" * 64,
            bundle_id=bundle.id,
            job_id=f"00000000-0000-0000-0000-00000000000{idx}",
            priority=JobPriority.HIGH.value,
            is_late=False,
            is_staff_submission=False,
            submitted_at=utc_now(),
        )
        GradingRun.objects.filter(id=out.grading_run_id).update(status=GradingStatus.GRADED.value)
        ids.append(out.submission_id)
    return problem, ids


@pytest.mark.django_db
def test_single_and_bulk_rejudge_preserve_old_runs_and_skip_learner_zset() -> None:
    problem, sub_ids = _seed_problem_and_submissions()
    broker = FakeRejudgeBroker()
    service = RejudgeService(broker=broker)

    single = service.rejudge_submission(sub_ids[0])
    assert single.run_no == 2
    assert single.status == GradingStatus.QUEUED.value
    assert broker.reserve_calls == 0
    assert broker.enqueued[-1][0] == JobPriority.LOW

    runs_for_first = list(GradingRun.objects.filter(submission_id=sub_ids[0]).order_by("run_no"))
    assert len(runs_for_first) == 2
    assert runs_for_first[0].status == GradingStatus.GRADED.value
    assert runs_for_first[0].trigger_kind == TriggerKind.INITIAL.value
    assert runs_for_first[1].trigger_kind == TriggerKind.REJUDGE.value
    assert runs_for_first[1].priority == JobPriority.LOW.value

    bulk = service.rejudge_problem(problem.id)
    assert bulk.total_rejudged == 2
    assert len(bulk.grading_run_ids) == 2
    assert broker.reserve_calls == 0
    assert all(priority == JobPriority.LOW for priority, _ in broker.enqueued)
