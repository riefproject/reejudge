from __future__ import annotations

from reejudge.core.contest_registry import get_contest_context_resolver
from reejudge.core.enums import GradingStatus
from reejudge.core.errors.exceptions import PermissionDeniedError, ResourceNotFoundError
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.problems.helpers import (
    mask_verdict_payload,
    resolve_effective_deadline,
    should_mask_correctness,
)
from reejudge.modules.problems.interfaces import (
    ContestDeadlineResolverPort,
    ProblemConfigRepositoryPort,
)
from reejudge.modules.problems.repositories import ProblemConfigRepository
from reejudge.modules.submissions.dtos import (
    AdminSubmissionFilterDTO,
    AdminSubmissionPageDTO,
    EditorStateDTO,
    SubmissionHistoryItemDTO,
    SubmissionRecordDTO,
)
from reejudge.modules.submissions.helpers import (
    raise_if_exam_window_blocked,
    resolve_editor_state,
)
from reejudge.modules.submissions.interfaces import SubmissionRepositoryPort
from reejudge.modules.submissions.repositories import SubmissionRepository


def _to_history_item(
    record: SubmissionRecordDTO,
    *,
    should_mask: bool,
) -> SubmissionHistoryItemDTO:
    masked = mask_verdict_payload(
        verdict=record.verdict,
        raw_score=record.raw_score,
        details_json=record.details_json,
        should_mask=should_mask,
    )
    return SubmissionHistoryItemDTO(
        submission_id=record.submission_id,
        problem_id=record.problem_id,
        course_id=record.course_id,
        user_id=record.user_id,
        language=record.language,
        status=record.status or GradingStatus.PENDING_ENQUEUE.value,
        verdict=masked.verdict,
        raw_score=masked.raw_score,
        max_time_ms=None if masked.is_masked else record.max_time_ms,
        max_memory_kb=None if masked.is_masked else record.max_memory_kb,
        is_late=record.is_late,
        is_staff_submission=record.is_staff_submission,
        is_masked=masked.is_masked,
        submitted_at=record.submitted_at,
        graded_at=record.graded_at,
        source_code=record.source_code,
        details_json=masked.details_json,
        problem_title=record.problem_title,
        problem_slug=record.problem_slug,
        chapter=record.chapter,
        subchapter=record.subchapter,
        username=record.username,
    )


class SubmissionQueryService:
    def __init__(
        self,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        submission_repo: SubmissionRepositoryPort | None = None,
        contest_deadline_resolver: ContestDeadlineResolverPort | None = None,
    ) -> None:
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._submission_repo: SubmissionRepositoryPort = (
            submission_repo if submission_repo is not None else SubmissionRepository()
        )
        self._contest_deadline_resolver = (
            contest_deadline_resolver
            if contest_deadline_resolver is not None
            else (get_contest_context_resolver() if problem_repo is None else None)
        )

    def list_problem_submissions_for_user(
        self,
        problem_id: int,
        *,
        user_id: int,
        is_staff: bool,
        limit: int = 50,
        offset: int = 0,
        order_by: tuple[str, ...] | None = None,
    ) -> list[SubmissionHistoryItemDTO]:
        problem = self._problem_repo.get_by_id(problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        contest_end = (
            self._contest_deadline_resolver.get_active_contest_end_time(problem.id)
            if self._contest_deadline_resolver is not None
            else None
        )
        effective_deadline = resolve_effective_deadline(
            contest_end_time=contest_end,
            config_due_date=problem.due_date,
        )
        mask = should_mask_correctness(
            show_correctness=problem.show_correctness,
            due_date=effective_deadline,
            now=utc_now(),
            is_staff=is_staff,
        )
        records = self._submission_repo.list_for_problem_user(
            problem_id,
            user_id,
            limit=limit,
            offset=offset,
            order_by=order_by,
        )
        return [_to_history_item(item, should_mask=mask) for item in records]

    def list_course_submissions_for_user(
        self,
        course_id: str,
        *,
        user_id: int,
        is_staff: bool,
        problem_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
        order_by: tuple[str, ...] | None = None,
    ) -> list[SubmissionHistoryItemDTO]:
        records = self._submission_repo.list_for_course_user(
            course_id,
            user_id,
            problem_id=problem_id,
            limit=limit,
            offset=offset,
            order_by=order_by,
        )
        now = utc_now()
        problem_mask_cache: dict[int, bool] = {}
        items: list[SubmissionHistoryItemDTO] = []
        for record in records:
            mask = problem_mask_cache.get(record.problem_id)
            if mask is None:
                problem = self._problem_repo.get_by_id(record.problem_id)
                if problem is None:
                    mask = False
                else:
                    contest_end = (
                        self._contest_deadline_resolver.get_active_contest_end_time(problem.id)
                        if self._contest_deadline_resolver is not None
                        else None
                    )
                    effective_deadline = resolve_effective_deadline(
                        contest_end_time=contest_end,
                        config_due_date=problem.due_date,
                    )
                    mask = should_mask_correctness(
                        show_correctness=problem.show_correctness,
                        due_date=effective_deadline,
                        now=now,
                        is_staff=is_staff,
                    )
                problem_mask_cache[record.problem_id] = mask
            items.append(_to_history_item(record, should_mask=mask))
        return items

    def list_course_submissions_for_admin(
        self,
        course_id: str,
        filters: AdminSubmissionFilterDTO | None = None,
    ) -> list[SubmissionHistoryItemDTO]:
        page = self.search_course_submissions_for_admin(course_id, filters)
        return list(page.results)

    def search_course_submissions_for_admin(
        self,
        course_id: str,
        filters: AdminSubmissionFilterDTO | None = None,
    ) -> AdminSubmissionPageDTO:
        effective = filters if filters is not None else AdminSubmissionFilterDTO()
        search_fn = getattr(self._submission_repo, "search_for_course_admin", None)
        if callable(search_fn):
            total_count, records = search_fn(course_id, effective)
        else:
            records = self._submission_repo.list_for_course_admin(
                course_id,
                problem_id=effective.problem_id,
                user_id=effective.user_id,
                status=effective.status,
                verdict=effective.verdict,
                include_source=effective.include_source,
                limit=effective.limit,
                offset=effective.offset,
            )
            total_count = len(records)
        items = tuple(_to_history_item(item, should_mask=False) for item in records)
        return AdminSubmissionPageDTO(total_count=total_count, results=items)

    def get_submission_detail(
        self,
        submission_id: int,
        *,
        actor_user_id: int,
        is_staff: bool,
    ) -> SubmissionHistoryItemDTO:
        record = self._submission_repo.get_submission_with_latest_run(
            submission_id,
            include_source=True,
        )
        if record is None:
            raise ResourceNotFoundError(
                "Submission not found.",
                details={"submission_id": submission_id},
            )
        if not is_staff and record.user_id != actor_user_id:
            raise PermissionDeniedError(
                "You do not have permission to view this submission.",
                details={"submission_id": submission_id},
            )
        problem = self._problem_repo.get_by_id(record.problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": record.problem_id},
            )
        contest_end = (
            self._contest_deadline_resolver.get_active_contest_end_time(problem.id)
            if self._contest_deadline_resolver is not None
            else None
        )
        effective_deadline = resolve_effective_deadline(
            contest_end_time=contest_end,
            config_due_date=problem.due_date,
        )
        mask = should_mask_correctness(
            show_correctness=problem.show_correctness,
            due_date=effective_deadline,
            now=utc_now(),
            is_staff=is_staff,
        )
        dto = _to_history_item(record, should_mask=mask)
        return SubmissionHistoryItemDTO(
            submission_id=dto.submission_id,
            problem_id=dto.problem_id,
            course_id=dto.course_id,
            user_id=dto.user_id,
            language=dto.language,
            status=dto.status,
            verdict=dto.verdict,
            raw_score=dto.raw_score,
            max_time_ms=dto.max_time_ms,
            max_memory_kb=dto.max_memory_kb,
            is_late=dto.is_late,
            is_staff_submission=dto.is_staff_submission,
            is_masked=dto.is_masked,
            submitted_at=dto.submitted_at,
            graded_at=dto.graded_at,
            source_code=dto.source_code,
            details_json=dto.details_json,
            problem_title=dto.problem_title or problem.title or problem.slug,
            problem_slug=dto.problem_slug or problem.slug,
            chapter=dto.chapter or problem.chapter,
            subchapter=dto.subchapter or problem.subchapter,
            username=dto.username,
        )

    def resolve_course_id_for_submission(self, submission_id: int) -> str:
        record = self._submission_repo.get_submission_with_latest_run(submission_id)
        return record.course_id if record is not None else ""

    def get_editor_state(
        self,
        problem_id: int,
        *,
        user_id: int,
        contest_id: int | None = None,
        is_staff: bool = False,
    ) -> EditorStateDTO:
        problem = self._problem_repo.get_by_id(problem_id)
        if problem is None:
            raise ResourceNotFoundError(
                "Problem configuration not found.",
                details={"problem_id": problem_id},
            )
        now = utc_now()
        if not is_staff:
            get_block = getattr(self._contest_deadline_resolver, "get_exam_window_block", None)
            if callable(get_block):
                raise_if_exam_window_blocked(
                    get_block(problem.id, contest_id=contest_id, now=now),
                    allow_after_end=True,
                )
        effective_languages = problem.allowed_languages
        get_langs = getattr(
            self._contest_deadline_resolver,
            "get_effective_allowed_languages",
            None,
        )
        if callable(get_langs):
            override = get_langs(
                problem.id,
                user_id=user_id,
                contest_id=contest_id,
                now=now,
            )
            if override:
                effective_languages = tuple(override)

        latest_by_lang = self._submission_repo.find_latest_with_source_per_language(
            problem_id,
            user_id,
            effective_languages,
        )
        return resolve_editor_state(
            problem_id=problem.id,
            allowed_languages=effective_languages,
            starter_code=problem.starter_code,
            latest_submissions=latest_by_lang,
            bank_problem_id=problem.bank_problem_id,
            time_limit_ms=problem.time_limit_ms,
            memory_limit_kb=problem.memory_limit_kb,
            statement_format=problem.statement_format,
            statement_html=problem.statement_html,
            grading_type=problem.grading_type,
            has_active_bundle=problem.active_bundle_id is not None,
            allow_custom_run=problem.allow_custom_run,
        )

    def resolve_course_id_for_problem(self, problem_id: int) -> str:
        problem = self._problem_repo.get_by_id(problem_id)
        return problem.course_id if problem is not None else ""
