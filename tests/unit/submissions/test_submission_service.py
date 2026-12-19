from __future__ import annotations

import io
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.core.files.storage import FileSystemStorage

from reejudge.core.enums import GradingStatus, JobPriority, LanguageCode, ProblemMode
from reejudge.core.errors.exceptions import (
    BrokerUnavailableError,
    InvalidLanguageError,
    MaxAttemptsExceededError,
    MaxPendingJobsExceededError,
    NoActiveTestcaseBundleError,
    PermissionDeniedError,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos import UploadBundleInputDTO
from reejudge.modules.bundles.repositories import TestcaseBundleRepository
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.grading.models import UserProblemScore
from reejudge.modules.problems.models import ProblemConfig
from reejudge.modules.problems.repositories import ProblemConfigRepository
from reejudge.modules.submissions.dtos import CustomRunInputDTO, SubmitCodeInputDTO
from reejudge.modules.submissions.models import CustomRun, Submission
from reejudge.modules.submissions.repositories import (
    CustomRunRepository,
    SubmissionRepository,
)
from reejudge.modules.submissions.services import CustomRunService, SubmissionService


class InMemoryJobBroker:
    def __init__(self) -> None:
        self.pending: dict[int, set[str]] = {}
        self.released: list[tuple[int, str]] = []
        self.enqueued: list[tuple[JobPriority, dict[str, Any]]] = []
        self.fail_enqueue: bool = False

    def reserve_pending_slot(
        self,
        *,
        user_id: int,
        job_id: str,
        now_sec: int,
        max_pending: int,
        ttl_sec: int = 300,
    ) -> bool:
        slots = self.pending.setdefault(user_id, set())
        if len(slots) >= max_pending:
            return False
        slots.add(job_id)
        return True

    def release_pending_slot(self, *, user_id: int, job_id: str) -> None:
        self.pending.setdefault(user_id, set()).discard(job_id)
        self.released.append((user_id, job_id))

    def enqueue_job(self, priority: JobPriority, payload: dict[str, Any]) -> str:
        if self.fail_enqueue:
            raise BrokerUnavailableError("Simulated Redis outage")
        self.enqueued.append((priority, payload))
        return f"1700000000000-{len(self.enqueued)}"

    def get_running_status(self, job_id: str) -> str | None:
        return None

    def invalidate_scoreboard(self, contest_id: int) -> None:
        return None


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _setup_problem_with_bundle(
    tmp_path: Path,
    *,
    mode: str = ProblemMode.EXAM.value,
    max_attempts: int | None = None,
    due_date_offset_hours: int | None = None,
    reject_late: bool = False,
    allow_custom_run: bool = True,
) -> tuple[ProblemConfig, DjangoBundleStorageAdapter]:
    due = utc_now() + timedelta(hours=due_date_offset_hours) if due_date_offset_hours else None
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:Org+CS101+2026+type@reejudge+block@svc_{ProblemConfig.objects.count()}",
        course_id="course-v1:Org+CS101+2026",
        slug="svc-prob",
        mode=mode,
        allowed_languages=[LanguageCode.C.value, LanguageCode.CPP20.value],
        max_attempts=max_attempts,
        due_date=due,
        reject_late_submissions=reject_late,
        allow_custom_run=allow_custom_run,
    )
    storage = DjangoBundleStorageAdapter(storage=FileSystemStorage(location=str(tmp_path)))
    bundle_svc = BundleService(ProblemConfigRepository(), TestcaseBundleRepository(), storage)
    bundle_svc.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=1,
            archive_bytes=_make_zip(
                {
                    "testdata/p_sample_1.in": b"1 2\n",
                    "testdata/p_sample_1.out": b"3\n",
                    "testdata/p_1_1.in": b"SECRET_INPUT\n",
                    "testdata/p_1_1.out": b"SECRET_OUTPUT\n",
                }
            ),
        )
    )
    problem.refresh_from_db()
    return problem, storage


@pytest.mark.django_db
def test_submit_validation_guards_and_zero_db_write_on_429(tmp_path: Path) -> None:
    broker = InMemoryJobBroker()
    service = SubmissionService(broker=broker)

    no_bundle_problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@no_tc",
        course_id="course-v1:Org+CS101+2026",
        slug="no-tc",
    )
    with pytest.raises(NoActiveTestcaseBundleError):
        service.submit_code(
            SubmitCodeInputDTO(
                problem_id=no_bundle_problem.id,
                course_id=no_bundle_problem.course_id,
                user_id=10,
                language=LanguageCode.CPP20.value,
                source_code="int main(){}",
            )
        )

    problem, _ = _setup_problem_with_bundle(tmp_path)
    with pytest.raises(InvalidLanguageError):
        service.submit_code(
            SubmitCodeInputDTO(
                problem_id=problem.id,
                course_id=problem.course_id,
                user_id=10,
                language=LanguageCode.PY312.value,
                source_code="print(1)",
            )
        )

    broker.pending[10] = {"j1", "j2"}
    with pytest.raises(MaxPendingJobsExceededError):
        service.submit_code(
            SubmitCodeInputDTO(
                problem_id=problem.id,
                course_id=problem.course_id,
                user_id=10,
                language=LanguageCode.CPP20.value,
                source_code="int main(){}",
            )
        )
    assert Submission.objects.count() == 0


@pytest.mark.django_db
def test_submit_max_attempts_rolls_back_zset_and_allows_upsolving(tmp_path: Path) -> None:
    broker = InMemoryJobBroker()
    service = SubmissionService(broker=broker)
    problem, _ = _setup_problem_with_bundle(tmp_path, max_attempts=2)

    UserProblemScore.objects.create(
        problem=problem,
        user_id=20,
        official_attempt_count=1,
    )

    first = service.submit_code(
        SubmitCodeInputDTO(
            problem_id=problem.id,
            course_id=problem.course_id,
            user_id=20,
            language=LanguageCode.CPP20.value,
            source_code="int main(){return 0;}",
        )
    )
    assert first.status == GradingStatus.QUEUED.value
    assert broker.enqueued[0][0] == JobPriority.HIGH

    with pytest.raises(MaxAttemptsExceededError):
        service.submit_code(
            SubmitCodeInputDTO(
                problem_id=problem.id,
                course_id=problem.course_id,
                user_id=20,
                language=LanguageCode.CPP20.value,
                source_code="int main(){return 1;}",
            )
        )
    assert len(broker.released) == 1
    assert len(broker.pending[20]) == 1

    late_problem, _ = _setup_problem_with_bundle(
        tmp_path,
        max_attempts=1,
        due_date_offset_hours=-2,
        reject_late=False,
    )
    UserProblemScore.objects.create(problem=late_problem, user_id=21, official_attempt_count=1)
    late_out = service.submit_code(
        SubmitCodeInputDTO(
            problem_id=late_problem.id,
            course_id=late_problem.course_id,
            user_id=21,
            language=LanguageCode.CPP20.value,
            source_code="int main(){return 0;}",
        )
    )
    assert late_out.is_late is True
    assert late_out.status == GradingStatus.QUEUED.value

    strict_late, _ = _setup_problem_with_bundle(
        tmp_path,
        due_date_offset_hours=-2,
        reject_late=True,
    )
    with pytest.raises(PermissionDeniedError):
        service.submit_code(
            SubmitCodeInputDTO(
                problem_id=strict_late.id,
                course_id=strict_late.course_id,
                user_id=22,
                language=LanguageCode.CPP20.value,
                source_code="int main(){return 0;}",
            )
        )


@pytest.mark.django_db
def test_submit_broker_outage_leaves_pending_enqueue_non_blocking(tmp_path: Path) -> None:
    broker = InMemoryJobBroker()
    broker.fail_enqueue = True
    service = SubmissionService(broker=broker)
    problem, _ = _setup_problem_with_bundle(tmp_path, mode=ProblemMode.PRACTICE.value)

    out = service.submit_code(
        SubmitCodeInputDTO(
            problem_id=problem.id,
            course_id=problem.course_id,
            user_id=30,
            language=LanguageCode.C.value,
            source_code="int main(void){return 0;}",
        )
    )
    assert out.status == GradingStatus.PENDING_ENQUEUE.value
    assert SubmissionRepository().count_in_flight_official(problem.id, 30) == 1


@pytest.mark.django_db
def test_custom_run_and_sample_testcases_never_leak_hidden_tc(tmp_path: Path) -> None:
    broker = InMemoryJobBroker()
    problem, storage = _setup_problem_with_bundle(tmp_path, allow_custom_run=True)
    service = CustomRunService(
        problem_repo=ProblemConfigRepository(),
        bundle_repo=TestcaseBundleRepository(),
        custom_run_repo=CustomRunRepository(),
        broker=broker,
        storage=storage,
    )

    out = service.run_custom(
        CustomRunInputDTO(
            problem_id=problem.id,
            user_id=40,
            language=LanguageCode.CPP20.value,
            source_code="int main(){return 0;}",
            custom_input="1 2\n",
        )
    )
    assert out.status == GradingStatus.QUEUED.value
    assert CustomRun.objects.filter(id=out.custom_run_id).exists()
    assert broker.enqueued[0][0] == JobPriority.LOW
    assert broker.enqueued[0][1]["bundle_sha256"] is None

    samples = service.get_sample_testcases(problem.id)
    assert samples == [{"case_index": 1, "input": "1 2\n", "output": "3\n"}]
    assert "SECRET_INPUT" not in str(samples)
    assert "SECRET_OUTPUT" not in str(samples)

    disabled_problem, _ = _setup_problem_with_bundle(tmp_path, allow_custom_run=False)
    with pytest.raises(PermissionDeniedError):
        service.run_custom(
            CustomRunInputDTO(
                problem_id=disabled_problem.id,
                user_id=40,
                language=LanguageCode.CPP20.value,
                source_code="int main(){return 0;}",
                custom_input="",
            )
        )
