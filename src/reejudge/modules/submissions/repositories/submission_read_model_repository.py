from __future__ import annotations

from datetime import datetime

from reejudge.core.enums import GradingStatus
from reejudge.core.host_registry import get_user_identity_adapter
from reejudge.core.interfaces.identity_interface import UserIdentityPort
from reejudge.core.pagination import paginate_queryset
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.dtos.submission_dto import (
    AdminSubmissionFilterDTO,
    SubmissionRecordDTO,
)
from reejudge.modules.submissions.models.submission_model import Submission
from reejudge.modules.submissions.models.submission_read_model import SubmissionReadModel
from reejudge.modules.submissions.models.submission_source_model import SubmissionSource


def _to_record_dto(
    row: SubmissionReadModel,
    *,
    source_code: str | None = None,
) -> SubmissionRecordDTO:
    return SubmissionRecordDTO(
        submission_id=row.submission_id,
        problem_id=row.problem_id,
        course_id=row.course_id,
        user_id=row.user_id,
        language=row.language,
        is_late=row.is_late,
        is_staff_submission=row.is_staff_submission,
        submitted_at=row.submitted_at,
        grading_run_id=None,
        job_id=None,
        bundle_id=None,
        run_no=None,
        status=row.status,
        verdict=row.verdict,
        raw_score=row.raw_score,
        max_time_ms=row.max_time_ms,
        max_memory_kb=row.max_memory_kb,
        details_json=None,
        graded_at=row.graded_at,
        source_code=source_code,
        problem_title=row.problem_title,
        problem_slug=row.problem_slug,
        chapter=row.chapter,
        subchapter=row.subchapter,
        username=row.username,
    )


class SubmissionReadModelRepository:
    def __init__(self, *, identity_port: UserIdentityPort | None = None) -> None:
        self._identity_port = identity_port

    def _get_identity_port(self) -> UserIdentityPort:
        return self._identity_port or get_user_identity_adapter()

    def upsert_for_submission(
        self,
        *,
        submission_id: int,
        problem_id: int,
        course_id: str,
        user_id: int,
        language: str,
        status: str,
        is_late: bool,
        is_staff_submission: bool,
        submitted_at: datetime,
        verdict: str | None = None,
        raw_score: float | None = None,
        max_time_ms: int | None = None,
        max_memory_kb: int | None = None,
        graded_at: datetime | None = None,
        username: str | None = None,
        problem_title: str | None = None,
        problem_slug: str | None = None,
        chapter: str | None = None,
        subchapter: str | None = None,
    ) -> None:
        if (
            problem_title is None
            or problem_slug is None
            or chapter is None
            or subchapter is None
        ):
            prob = (
                ProblemConfig.objects.filter(id=problem_id)
                .values("title", "slug", "chapter", "subchapter")
                .first()
            )
            if prob is not None:
                slug_val = str(prob["slug"] or "")
                problem_slug = slug_val if problem_slug is None else problem_slug
                problem_title = (
                    str(prob["title"] or slug_val) if problem_title is None else problem_title
                )
                chapter = str(prob["chapter"] or "") if chapter is None else chapter
                subchapter = str(prob["subchapter"] or "") if subchapter is None else subchapter
        resolved_username = (
            self._get_identity_port().get_username(user_id)
            if username is None
            else username
        )

        SubmissionReadModel.objects.update_or_create(
            submission_id=submission_id,
            defaults={
                "problem_id": problem_id,
                "course_id": course_id,
                "user_id": user_id,
                "username": resolved_username,
                "problem_title": problem_title or "",
                "problem_slug": problem_slug or "",
                "chapter": chapter or "",
                "subchapter": subchapter or "",
                "language": language,
                "status": status,
                "verdict": verdict,
                "raw_score": raw_score,
                "max_time_ms": max_time_ms,
                "max_memory_kb": max_memory_kb,
                "is_late": is_late,
                "is_staff_submission": is_staff_submission,
                "submitted_at": submitted_at,
                "graded_at": graded_at,
            },
        )

    def update_status_by_grading_run(self, grading_run_id: int, *, status: str) -> int:
        sub_id = (
            Submission.objects.filter(latest_grading_run_id=grading_run_id)
            .values_list("id", flat=True)
            .first()
        )
        if sub_id is None:
            return 0
        return int(SubmissionReadModel.objects.filter(submission_id=sub_id).update(status=status))

    def update_grading_state(
        self,
        submission_id: int,
        *,
        status: str,
        verdict: str | None,
        raw_score: float | None,
        max_time_ms: int | None,
        max_memory_kb: int | None,
        graded_at: datetime | None,
    ) -> int:
        return int(
            SubmissionReadModel.objects.filter(submission_id=submission_id).update(
                status=status,
                verdict=verdict,
                raw_score=raw_score,
                max_time_ms=max_time_ms,
                max_memory_kb=max_memory_kb,
                graded_at=graded_at,
            )
        )

    def sync_problem_metadata(
        self,
        problem_id: int,
        *,
        course_id: str,
        problem_title: str,
        problem_slug: str,
        chapter: str,
        subchapter: str = "",
    ) -> int:
        return int(
            SubmissionReadModel.objects.filter(problem_id=problem_id).update(
                course_id=course_id,
                problem_title=problem_title,
                problem_slug=problem_slug,
                chapter=chapter,
                subchapter=subchapter,
            )
        )

    def search_for_course_admin(
        self,
        course_id: str,
        filters: AdminSubmissionFilterDTO,
    ) -> tuple[int, list[SubmissionRecordDTO]]:
        if (
            not SubmissionReadModel.objects.for_course(course_id).exists()
            and Submission.objects.for_course(course_id).exists()
        ):
            self.backfill_for_course(course_id)

        base_qs = SubmissionReadModel.objects.for_course(course_id).filter_admin(
            problem_id=filters.problem_id,
            user_id=filters.user_id,
            status=filters.status,
            verdict=filters.verdict,
            title=filters.title,
            course=filters.course,
            chapter=filters.chapter,
            subchapter=filters.subchapter,
            slug=filters.slug,
            username=filters.username,
            search=filters.search,
        )
        if filters.page_request is not None:
            total_count, rows = paginate_queryset(base_qs, filters.page_request)
        else:
            total_count = int(base_qs.count())
            rows = list(
                base_qs.order_by("-submitted_at", "-submission_id")[
                    filters.offset : filters.offset + filters.limit
                ]
            )
        source_map: dict[int, str] = {}
        if filters.include_source and rows:
            sub_ids = [row.submission_id for row in rows]
            source_map = dict(
                SubmissionSource.objects.filter(submission_id__in=sub_ids).values_list(
                    "submission_id",
                    "source_code",
                )
            )
        return total_count, [
            _to_record_dto(
                row,
                source_code=source_map.get(row.submission_id) if filters.include_source else None,
            )
            for row in rows
        ]

    def backfill_for_course(self, course_id: str) -> int:
        submissions = list(
            Submission.objects.for_course(course_id)
            .select_related("problem", "latest_grading_run")
            .order_by("id")
        )
        return self._backfill_submissions(submissions)

    def backfill_all(self) -> int:
        submissions = list(
            Submission.objects.select_related("problem", "latest_grading_run").order_by("id")
        )
        return self._backfill_submissions(submissions)

    def _backfill_submissions(self, submissions: list[Submission]) -> int:
        if not submissions:
            return 0
        identities = self._get_identity_port().resolve_identities(
            {sub.user_id for sub in submissions}
        )
        usernames = {uid: dto.username for uid, dto in identities.items()}
        synced = 0
        for sub in submissions:
            problem = sub.problem
            if problem.course_id and sub.course_id != problem.course_id:
                sub.course_id = problem.course_id
                sub.save(update_fields=["course_id"])
            run = sub.latest_grading_run
            self.upsert_for_submission(
                submission_id=sub.id,
                problem_id=sub.problem_id,
                course_id=problem.course_id or sub.course_id,
                user_id=sub.user_id,
                username=usernames.get(sub.user_id, ""),
                problem_title=problem.title or problem.slug,
                problem_slug=problem.slug,
                chapter=problem.chapter,
                subchapter=problem.subchapter,
                language=sub.language,
                status=run.status if run is not None else GradingStatus.PENDING_ENQUEUE.value,
                verdict=run.verdict if run is not None else None,
                raw_score=run.raw_score if run is not None else None,
                max_time_ms=run.max_time_ms if run is not None else None,
                max_memory_kb=run.max_memory_kb if run is not None else None,
                is_late=sub.is_late,
                is_staff_submission=sub.is_staff_submission,
                submitted_at=sub.submitted_at,
                graded_at=run.graded_at if run is not None else None,
            )
            synced += 1
        return synced
