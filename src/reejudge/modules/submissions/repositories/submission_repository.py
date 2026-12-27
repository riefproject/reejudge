from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from django.db import transaction
from django.db.models import Max

from reejudge.core.enums import GradingStatus, JobPriority, TriggerKind
from reejudge.core.errors.exceptions import ResourceNotFoundError
from reejudge.modules.grading.models.grading_run_model import GradingRun
from reejudge.modules.grading.repositories.grading_run_repository import GradingRunRepository
from reejudge.modules.grading.repositories.user_problem_score_repository import (
    UserProblemScoreRepository,
)
from reejudge.modules.submissions.dtos.editor_state_dto import LatestLanguageSubmissionDTO
from reejudge.modules.submissions.dtos.submission_dto import (
    AdminSubmissionFilterDTO,
    RejudgeResultDTO,
    SubmissionRecordDTO,
    SubmitCodeOutputDTO,
    UserScoreSnapshotDTO,
)
from reejudge.modules.submissions.models.submission_model import Submission
from reejudge.modules.submissions.models.submission_source_model import SubmissionSource
from reejudge.modules.submissions.repositories.submission_read_model_repository import (
    SubmissionReadModelRepository,
)


def _to_record_dto(sub: Submission, *, include_source: bool = False) -> SubmissionRecordDTO:
    run = sub.latest_grading_run
    source_code: str | None = None
    if include_source:
        source_obj = getattr(sub, "source", None)
        if source_obj is not None:
            source_code = source_obj.source_code
    problem = getattr(sub, "problem", None)
    bank = getattr(problem, "bank_problem", None) if problem is not None else None
    problem_slug = ""
    problem_title = ""
    chapter = ""
    subchapter = ""
    if problem is not None:
        bank_slug = getattr(bank, "slug", "") or ""
        bank_title = getattr(bank, "title", "") or ""
        problem_slug = bank_slug or problem.slug or ""
        problem_title = problem.title or bank_title or problem_slug
        chapter = problem.chapter or ""
        subchapter = problem.subchapter or ""
    return SubmissionRecordDTO(
        submission_id=sub.id,
        problem_id=sub.problem_id,
        course_id=sub.course_id,
        user_id=sub.user_id,
        language=sub.language,
        is_late=sub.is_late,
        is_staff_submission=sub.is_staff_submission,
        submitted_at=sub.submitted_at,
        grading_run_id=run.id if run is not None else None,
        job_id=run.job_id if run is not None else None,
        bundle_id=run.bundle_id if run is not None else None,
        run_no=run.run_no if run is not None else None,
        status=run.status if run is not None else None,
        verdict=run.verdict if run is not None else None,
        raw_score=run.raw_score if run is not None else None,
        max_time_ms=run.max_time_ms if run is not None else None,
        max_memory_kb=run.max_memory_kb if run is not None else None,
        details_json=dict(run.details_json) if run is not None and run.details_json else None,
        graded_at=run.graded_at if run is not None else None,
        source_code=source_code,
        problem_title=problem_title,
        problem_slug=problem_slug,
        chapter=chapter,
        subchapter=subchapter,
        bank_problem_id=(
            int(problem.bank_problem_id)
            if problem is not None and problem.bank_problem_id is not None
            else None
        ),
    )


class SubmissionRepository:
    def __init__(
        self,
        *,
        grading_run_repo: GradingRunRepository | None = None,
        user_score_repo: UserProblemScoreRepository | None = None,
        read_model_repo: SubmissionReadModelRepository | None = None,
    ) -> None:
        self._grading_run_repo = grading_run_repo or GradingRunRepository()
        self._user_score_repo = user_score_repo or UserProblemScoreRepository()
        self._read_model_repo = read_model_repo or SubmissionReadModelRepository()

    def create_official_submission_with_run(
        self,
        *,
        problem_id: int,
        course_id: str,
        user_id: int,
        language: str,
        source_code: str,
        source_size_bytes: int,
        source_sha256: str,
        bundle_id: int,
        job_id: str,
        priority: str,
        is_late: bool,
        is_staff_submission: bool,
        submitted_at: datetime,
    ) -> SubmitCodeOutputDTO:
        with transaction.atomic():
            sub = Submission.objects.create(
                problem_id=problem_id,
                course_id=course_id,
                user_id=user_id,
                language=language,
                is_late=is_late,
                is_staff_submission=is_staff_submission,
                submitted_at=submitted_at,
            )
            SubmissionSource.objects.create(
                submission=sub,
                source_code=source_code,
                source_size_bytes=source_size_bytes,
                source_sha256=source_sha256,
            )
            run = GradingRun.objects.create(
                job_id=job_id,
                submission=sub,
                bundle_id=bundle_id,
                run_no=1,
                trigger_kind=TriggerKind.INITIAL.value,
                priority=priority,
                status=GradingStatus.PENDING_ENQUEUE.value,
            )
            sub.latest_grading_run = run
            sub.save(update_fields=["latest_grading_run"])
            self._read_model_repo.upsert_for_submission(
                submission_id=sub.id,
                problem_id=problem_id,
                course_id=course_id,
                user_id=user_id,
                language=language,
                status=run.status,
                is_late=is_late,
                is_staff_submission=is_staff_submission,
                submitted_at=submitted_at,
            )

        return SubmitCodeOutputDTO(
            submission_id=sub.id,
            grading_run_id=run.id,
            job_id=run.job_id,
            status=run.status,
            is_late=sub.is_late,
            submitted_at=sub.submitted_at,
        )

    def mark_run_queued_if_pending(self, grading_run_id: int, broker_msg_id: str) -> int:
        updated = self._grading_run_repo.mark_queued_if_pending(grading_run_id, broker_msg_id)
        if updated > 0:
            self._read_model_repo.update_status_by_grading_run(
                grading_run_id,
                status=GradingStatus.QUEUED.value,
            )
        return updated

    def create_rejudge_run(
        self,
        *,
        submission_id: int,
        bundle_id: int,
        job_id: str,
        priority: str = JobPriority.LOW.value,
    ) -> RejudgeResultDTO:
        with transaction.atomic():
            sub = Submission.objects.select_for_update().filter(id=submission_id).first()
            if sub is None:
                raise ResourceNotFoundError(
                    "Submission not found.",
                    details={"submission_id": submission_id},
                )
            max_no = GradingRun.objects.filter(submission_id=submission_id).aggregate(
                max_run=Max("run_no")
            )["max_run"]
            next_run_no = int(max_no or 0) + 1
            run = GradingRun.objects.create(
                job_id=job_id,
                submission=sub,
                bundle_id=bundle_id,
                run_no=next_run_no,
                trigger_kind=TriggerKind.REJUDGE.value,
                priority=priority,
                status=GradingStatus.PENDING_ENQUEUE.value,
            )
            sub.latest_grading_run = run
            sub.save(update_fields=["latest_grading_run"])
            self._read_model_repo.update_grading_state(
                sub.id,
                status=run.status,
                verdict=None,
                raw_score=None,
                max_time_ms=None,
                max_memory_kb=None,
                graded_at=None,
            )

        return RejudgeResultDTO(
            submission_id=sub.id,
            grading_run_id=run.id,
            run_no=run.run_no,
            job_id=run.job_id,
            status=run.status,
        )

    def count_in_flight_official(self, problem_id: int, user_id: int) -> int:
        return int(Submission.objects.in_flight_official_for(problem_id, user_id).count())

    def get_submission_with_latest_run(
        self,
        submission_id: int,
        *,
        include_source: bool = False,
    ) -> SubmissionRecordDTO | None:
        qs = Submission.objects.with_latest_run()
        if include_source:
            qs = qs.with_source()
        sub = qs.filter(id=submission_id).first()
        return _to_record_dto(sub, include_source=include_source) if sub is not None else None

    def list_for_problem_user(
        self,
        problem_id: int,
        user_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
        order_by: tuple[str, ...] | None = None,
    ) -> list[SubmissionRecordDTO]:
        ordering = order_by or ("-submitted_at", "-id")
        qs = (
            Submission.objects.for_problem_and_user(problem_id, user_id)
            .with_latest_run()
            .order_by(*ordering)[offset : offset + limit]
        )
        return [_to_record_dto(item) for item in qs]

    def list_for_course_user(
        self,
        course_id: str,
        user_id: int,
        *,
        problem_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
        order_by: tuple[str, ...] | None = None,
    ) -> list[SubmissionRecordDTO]:
        ordering = order_by or ("-submitted_at", "-id")
        qs = Submission.objects.for_course(course_id).filter(user_id=user_id).with_latest_run()
        if problem_id is not None:
            qs = qs.filter(problem_id=problem_id)
        qs = qs.order_by(*ordering)[offset : offset + limit]
        return [_to_record_dto(item) for item in qs]

    def list_for_course_admin(
        self,
        course_id: str,
        *,
        problem_id: int | None = None,
        user_id: int | None = None,
        status: str | None = None,
        verdict: str | None = None,
        title: str | None = None,
        course: str | None = None,
        chapter: str | None = None,
        subchapter: str | None = None,
        slug: str | None = None,
        username: str | None = None,
        include_source: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SubmissionRecordDTO]:
        _, rows = self.search_for_course_admin(
            course_id,
            AdminSubmissionFilterDTO(
                problem_id=problem_id,
                user_id=user_id,
                status=status,
                verdict=verdict,
                title=title,
                course=course,
                chapter=chapter,
                subchapter=subchapter,
                slug=slug,
                username=username,
                include_source=include_source,
                limit=limit,
                offset=offset,
            ),
        )
        return rows

    def search_for_course_admin(
        self,
        course_id: str,
        filters: AdminSubmissionFilterDTO,
    ) -> tuple[int, list[SubmissionRecordDTO]]:
        return self._read_model_repo.search_for_course_admin(course_id, filters)

    def list_ids_for_problem(self, problem_id: int) -> list[int]:
        return list(
            Submission.objects.filter(problem_id=problem_id)
            .order_by("id")
            .values_list("id", flat=True)
        )

    def find_latest_with_source_per_language(
        self,
        problem_id: int,
        user_id: int,
        allowed_languages: Sequence[str],
        *,
        since: datetime | None = None,
    ) -> dict[str, LatestLanguageSubmissionDTO]:
        target_languages = set(allowed_languages)
        if not target_languages:
            return {}

        latest_id_by_lang: dict[str, int] = {}
        qs = Submission.objects.for_problem_and_user(problem_id, user_id).for_languages(
            list(target_languages)
        )
        if since is not None:
            qs = qs.filter(submitted_at__gte=since)
        rows = qs.order_by("-submitted_at", "-id").values("id", "language")
        for row in rows:
            lang = str(row["language"])
            if lang not in latest_id_by_lang:
                latest_id_by_lang[lang] = int(row["id"])
                if len(latest_id_by_lang) == len(target_languages):
                    break

        if not latest_id_by_lang:
            return {}

        submissions = Submission.objects.filter(id__in=latest_id_by_lang.values()).with_source()
        result: dict[str, LatestLanguageSubmissionDTO] = {}
        for sub in submissions:
            source_obj = getattr(sub, "source", None)
            result[sub.language] = LatestLanguageSubmissionDTO(
                language=sub.language,
                submission_id=sub.id,
                source_code=source_obj.source_code if source_obj is not None else "",
                submitted_at=sub.submitted_at,
            )
        return result

    def lock_or_create_user_score(
        self,
        problem_id: int,
        user_id: int,
        *,
        max_score: float = 100.0,
    ) -> UserScoreSnapshotDTO:
        score = self._user_score_repo.lock_or_create(
            problem_id,
            user_id,
            max_score=max_score,
        )
        return UserScoreSnapshotDTO(
            id=score.id,
            problem_id=score.problem_id,
            user_id=score.user_id,
            effective_score=score.effective_score,
            max_score=score.max_score,
            official_attempt_count=score.official_attempt_count,
        )
