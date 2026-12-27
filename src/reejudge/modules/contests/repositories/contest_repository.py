from __future__ import annotations

from datetime import datetime

from django.contrib.auth import get_user_model
from django.db import transaction

from reejudge.core.helpers.time_helper import to_utc, utc_now
from reejudge.core.interfaces.contest_context_interface import (
    ActiveExamBankLockDTO,
    ActiveExamSessionDTO,
    ExamWindowBlockDTO,
)
from reejudge.core.types import is_set
from reejudge.modules.contests.dtos.contest_dto import (
    ContestDTO,
    ContestProblemEntryInputDTO,
    ContestProblemItemDTO,
    ContestSubmissionRowDTO,
    CreateContestInputDTO,
    UpdateContestInputDTO,
)
from reejudge.modules.contests.models.contest_exam_session_model import ContestExamSession
from reejudge.modules.contests.models.contest_model import Contest
from reejudge.modules.contests.models.contest_problem_model import ContestProblem
from reejudge.modules.contests.models.contest_virtual_session_model import ContestVirtualSession
from reejudge.modules.submissions.models.submission_model import Submission


def _to_contest_dto(contest: Contest) -> ContestDTO:
    entries = sorted(
        contest.contest_problems.all(),
        key=lambda item: (item.sort_order, item.alias, item.id),
    )
    problems = tuple(
        ContestProblemItemDTO(
            problem_id=entry.problem_id,
            alias=entry.alias,
            sort_order=entry.sort_order,
            max_score=float(entry.problem.max_score),
            problem_title=entry.problem.title or entry.problem.slug,
            chapter=entry.problem.chapter,
            subchapter=entry.problem.subchapter,
            grading_type=entry.problem.grading_type,
            allow_custom_run=bool(entry.problem.allow_custom_run),
        )
        for entry in entries
    )
    return ContestDTO(
        id=contest.id,
        course_id=contest.course_id,
        title=contest.title,
        style=contest.style,
        start_time=contest.start_time,
        end_time=contest.end_time,
        freeze_time=contest.freeze_time,
        unfrozen_at=contest.unfrozen_at,
        wrong_submission_penalty_minutes=contest.wrong_submission_penalty_minutes,
        allow_virtual=contest.allow_virtual,
        allowed_languages=tuple(contest.allowed_languages or ()),
        bound_subsection_usage_key=contest.bound_subsection_usage_key,
        enforce_exam_window=contest.enforce_exam_window,
        isolate_exam_session=contest.isolate_exam_session,
        strict_tab_focus=contest.strict_tab_focus,
        max_tab_switches=contest.max_tab_switches,
        tab_switch_grace_seconds=contest.tab_switch_grace_seconds,
        allow_custom_run_override=contest.allow_custom_run_override,
        scoreboard_visibility=contest.scoreboard_visibility,
        is_active=contest.is_active,
        created_at=contest.created_at,
        problems=problems,
    )


class ContestRepository:
    def get_by_id(self, contest_id: int) -> ContestDTO | None:
        contest = Contest.objects.with_problems().filter(id=contest_id).first()
        return _to_contest_dto(contest) if contest is not None else None

    def get_by_bound_subsection(self, subsection_usage_key: str) -> ContestDTO | None:
        contest = (
            Contest.objects.with_problems()
            .filter(bound_subsection_usage_key=subsection_usage_key)
            .first()
        )
        return _to_contest_dto(contest) if contest is not None else None

    def list_bound_for_course(self, course_id: str) -> list[ContestDTO]:
        qs = (
            Contest.objects.for_course(course_id)
            .with_problems()
            .filter(bound_subsection_usage_key__isnull=False)
            .exclude(bound_subsection_usage_key="")
            .order_by("id")
        )
        return [_to_contest_dto(item) for item in qs]

    def list_for_course(self, course_id: str) -> list[ContestDTO]:
        qs = Contest.objects.for_course(course_id).with_problems().order_by("-start_time", "-id")
        return [_to_contest_dto(item) for item in qs]

    def create_contest(self, dto: CreateContestInputDTO) -> ContestDTO:
        with transaction.atomic():
            contest = Contest.objects.create(
                course_id=dto.course_id,
                title=dto.title,
                style=dto.style,
                start_time=dto.start_time,
                end_time=dto.end_time,
                freeze_time=dto.freeze_time,
                wrong_submission_penalty_minutes=dto.wrong_submission_penalty_minutes,
                allow_virtual=dto.allow_virtual,
                allowed_languages=list(dto.allowed_languages),
                bound_subsection_usage_key=dto.bound_subsection_usage_key or None,
                enforce_exam_window=bool(dto.enforce_exam_window),
                isolate_exam_session=bool(dto.isolate_exam_session),
                strict_tab_focus=bool(dto.strict_tab_focus),
                max_tab_switches=int(dto.max_tab_switches),
                tab_switch_grace_seconds=int(dto.tab_switch_grace_seconds),
                allow_custom_run_override=dto.allow_custom_run_override,
                scoreboard_visibility=dto.scoreboard_visibility,
                is_active=dto.is_active,
            )
            _replace_problem_links(contest.id, dto.problems)
        reloaded = Contest.objects.with_problems().get(id=contest.id)
        return _to_contest_dto(reloaded)

    def update_contest(self, contest_id: int, dto: UpdateContestInputDTO) -> ContestDTO | None:
        with transaction.atomic():
            contest = Contest.objects.select_for_update().filter(id=contest_id).first()
            if contest is None:
                return None

            changed_fields: list[str] = []
            for field_name in (
                "title",
                "style",
                "start_time",
                "end_time",
                "freeze_time",
                "wrong_submission_penalty_minutes",
                "allow_virtual",
                "allowed_languages",
                "bound_subsection_usage_key",
                "enforce_exam_window",
                "isolate_exam_session",
                "strict_tab_focus",
                "max_tab_switches",
                "tab_switch_grace_seconds",
                "allow_custom_run_override",
                "scoreboard_visibility",
                "is_active",
            ):
                val = getattr(dto, field_name)
                if is_set(val):
                    if field_name == "allowed_languages" and isinstance(val, tuple):
                        val = list(val)
                    if field_name == "bound_subsection_usage_key" and not val:
                        val = None
                    setattr(contest, field_name, val)
                    changed_fields.append(field_name)

            if changed_fields:
                contest.save(update_fields=changed_fields)
                if "end_time" in changed_fields:
                    ContestExamSession.objects.filter(
                        contest_id=contest.id,
                        finished_at__isnull=True,
                    ).update(ends_at=contest.end_time)
            if is_set(dto.problems):
                _replace_problem_links(contest.id, dto.problems)

        reloaded = Contest.objects.with_problems().get(id=contest_id)
        return _to_contest_dto(reloaded)

    def list_contest_submissions_for_leaderboard(
        self,
        contest: ContestDTO,
        *,
        before_time: datetime | None = None,
    ) -> list[ContestSubmissionRowDTO]:
        problem_ids = [p.problem_id for p in contest.problems]
        if not problem_ids:
            return []

        qs = (
            Submission.objects.for_course(contest.course_id)
            .official_on_time()
            .with_latest_run()
            .filter(
                problem_id__in=problem_ids,
                submitted_at__gte=contest.start_time,
                submitted_at__lte=contest.end_time,
            )
        )
        if before_time is not None:
            qs = qs.filter(submitted_at__lt=before_time)
        qs = qs.order_by("submitted_at", "id")
        return _to_submission_rows(qs)

    def list_user_submissions_in_window(
        self,
        contest: ContestDTO,
        *,
        user_id: int,
        start_at: datetime,
        end_at: datetime,
    ) -> list[ContestSubmissionRowDTO]:
        problem_ids = [p.problem_id for p in contest.problems]
        if not problem_ids:
            return []
        qs = (
            Submission.objects.for_course(contest.course_id)
            .with_latest_run()
            .filter(
                user_id=user_id,
                problem_id__in=problem_ids,
                is_staff_submission=False,
                submitted_at__gte=start_at,
                submitted_at__lte=end_at,
            )
            .order_by("submitted_at", "id")
        )
        return _to_submission_rows(qs)

    def resolve_participant_identities(
        self,
        user_ids: set[int],
    ) -> dict[int, tuple[str, str]]:
        if not user_ids:
            return {}
        user_model = get_user_model()
        profile_names: dict[int, str] = {}
        try:
            from common.djangoapps.student.models import (  # type: ignore[import-not-found]
                UserProfile,
            )

            profile_names = {
                int(uid): str(name or "").strip()
                for uid, name in UserProfile.objects.filter(user_id__in=user_ids).values_list(
                    "user_id", "name"
                )
            }
        except Exception:
            profile_names = {}

        identities: dict[int, tuple[str, str]] = {}
        for uid, username, first_name, last_name in user_model.objects.filter(
            id__in=user_ids
        ).values_list("id", "username", "first_name", "last_name"):
            int_uid = int(uid)
            clean_username = str(username or "").strip()
            full_name = f"{str(first_name or '').strip()} {str(last_name or '').strip()}".strip()
            display_name = profile_names.get(int_uid) or full_name or clean_username
            identities[int_uid] = (clean_username, display_name)
        return identities


class ContestDeadlineResolver:
    """Implements ContestDeadlineResolverPort and ContestLookupPort via oj_contest_problem."""

    def get_active_contest_end_time(self, problem_id: int) -> datetime | None:
        entry = (
            ContestProblem.objects.for_problem(problem_id)
            .filter(contest__is_active=True)
            .order_by("contest__end_time")
            .first()
        )
        return entry.contest.end_time if entry is not None else None

    def get_effective_allowed_languages(
        self,
        problem_id: int,
        *,
        user_id: int | None = None,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> tuple[str, ...] | None:
        if contest_id is not None:
            entry = (
                ContestProblem.objects.for_problem(problem_id)
                .filter(contest_id=contest_id)
                .select_related("contest")
                .first()
            )
            if entry is not None and entry.contest.allowed_languages:
                return tuple(entry.contest.allowed_languages)
            return None

        current_time = now or utc_now()
        active_entries = list(
            ContestProblem.objects.for_problem(problem_id)
            .filter(
                contest__is_active=True,
                contest__start_time__lte=current_time,
                contest__end_time__gte=current_time,
            )
            .select_related("contest")
            .order_by("contest__end_time", "contest_id")
        )
        for entry in active_entries:
            if entry.contest.allowed_languages:
                return tuple(entry.contest.allowed_languages)

        if user_id is not None:
            virtual_contest_ids = list(
                ContestVirtualSession.objects.filter(
                    user_id=user_id,
                    started_at__lte=current_time,
                    ends_at__gte=current_time,
                    contest__is_active=True,
                ).values_list("contest_id", flat=True)
            )
            if virtual_contest_ids:
                virtual_entries = list(
                    ContestProblem.objects.for_problem(problem_id)
                    .filter(contest_id__in=virtual_contest_ids)
                    .select_related("contest")
                    .order_by("contest__end_time", "contest_id")
                )
                for entry in virtual_entries:
                    if entry.contest.allowed_languages:
                        return tuple(entry.contest.allowed_languages)
        return None

    def get_effective_allow_custom_run(
        self,
        problem_id: int,
        *,
        user_id: int | None = None,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> bool | None:
        if contest_id is not None:
            entry = (
                ContestProblem.objects.for_problem(problem_id)
                .filter(contest_id=contest_id, contest__is_active=True)
                .select_related("contest")
                .first()
            )
            if entry is not None and entry.contest.allow_custom_run_override is not None:
                return bool(entry.contest.allow_custom_run_override)
            return None

        current_time = now or utc_now()
        active_entries = list(
            ContestProblem.objects.for_problem(problem_id)
            .filter(
                contest__is_active=True,
                contest__start_time__lte=current_time,
                contest__end_time__gte=current_time,
            )
            .select_related("contest")
            .order_by(
                "-contest__strict_tab_focus",
                "-contest__enforce_exam_window",
                "contest__end_time",
                "contest_id",
            )
        )
        for entry in active_entries:
            if entry.contest.allow_custom_run_override is not None:
                return bool(entry.contest.allow_custom_run_override)

        if user_id is not None:
            virtual_contest_ids = list(
                ContestVirtualSession.objects.filter(
                    user_id=user_id,
                    started_at__lte=current_time,
                    ends_at__gte=current_time,
                    contest__is_active=True,
                ).values_list("contest_id", flat=True)
            )
            if virtual_contest_ids:
                virtual_entries = list(
                    ContestProblem.objects.for_problem(problem_id)
                    .filter(contest_id__in=virtual_contest_ids)
                    .select_related("contest")
                    .order_by("contest__end_time", "contest_id")
                )
                for entry in virtual_entries:
                    if entry.contest.allow_custom_run_override is not None:
                        return bool(entry.contest.allow_custom_run_override)
        return None

    def get_exam_window_block(
        self,
        problem_id: int,
        *,
        contest_id: int | None = None,
        user_id: int | None = None,
        now: datetime | None = None,
    ) -> ExamWindowBlockDTO | None:
        current_time = now or utc_now()
        qs = (
            ContestProblem.objects.for_problem(problem_id)
            .filter(contest__is_active=True, contest__enforce_exam_window=True)
            .select_related("contest")
            .order_by("contest__start_time", "contest_id")
        )
        if contest_id is not None:
            qs = qs.filter(contest_id=contest_id)

        entries = list(qs)
        if not entries:
            return None

        finished_contest_ids: set[int] = set()
        if user_id is not None:
            finished_contest_ids = set(
                ContestExamSession.objects.filter(
                    user_id=user_id,
                    contest_id__in=[e.contest_id for e in entries],
                    finished_at__isnull=False,
                ).values_list("contest_id", flat=True)
            )

        # If any enforced exam contest containing this problem is currently open for this user,
        # allow access.
        open_entries = [
            e
            for e in entries
            if e.contest.start_time <= current_time <= e.contest.end_time
            and e.contest_id not in finished_contest_ids
        ]
        if open_entries:
            return None

        # If user explicitly finished the currently open exam session, treat it as ENDED for them.
        finished_open = [
            e.contest
            for e in entries
            if e.contest.start_time <= current_time <= e.contest.end_time
            and e.contest_id in finished_contest_ids
        ]
        if finished_open:
            target = finished_open[0]
            return ExamWindowBlockDTO(
                reason="ENDED",
                contest_id=target.id,
                contest_title=target.title,
                start_time=target.start_time,
                end_time=target.end_time,
            )

        # Prefer upcoming NOT_STARTED lock over ENDED lock if multiple exist.
        upcoming = [e.contest for e in entries if current_time < e.contest.start_time]
        if upcoming:
            target = upcoming[0]
            return ExamWindowBlockDTO(
                reason="NOT_STARTED",
                contest_id=target.id,
                contest_title=target.title,
                start_time=target.start_time,
                end_time=target.end_time,
            )

        ended = sorted(
            (e.contest for e in entries if current_time > e.contest.end_time),
            key=lambda c: c.end_time,
            reverse=True,
        )
        if ended:
            target = ended[0]
            return ExamWindowBlockDTO(
                reason="ENDED",
                contest_id=target.id,
                contest_title=target.title,
                start_time=target.start_time,
                end_time=target.end_time,
            )
        return None

    def list_active_exam_bank_locks(
        self,
        *,
        now: datetime | None = None,
    ) -> list[ActiveExamBankLockDTO]:
        current_time = now or utc_now()
        contests = (
            Contest.objects.filter(
                is_active=True,
                enforce_exam_window=True,
                start_time__lte=current_time,
                end_time__gte=current_time,
            )
            .prefetch_related("contest_problems__problem")
            .order_by("end_time", "id")
        )
        locks: list[ActiveExamBankLockDTO] = []
        for contest in contests:
            prob_ids: set[int] = set()
            bank_ids: set[int] = set()
            for cp in contest.contest_problems.all():
                prob_ids.add(int(cp.problem_id))
                bank_id = getattr(cp.problem, "bank_problem_id", None)
                if bank_id is not None:
                    bank_ids.add(int(bank_id))
            if prob_ids:
                locks.append(
                    ActiveExamBankLockDTO(
                        contest_id=contest.id,
                        contest_title=contest.title,
                        start_time=contest.start_time,
                        end_time=contest.end_time,
                        exam_problem_ids=frozenset(prob_ids),
                        exam_bank_problem_ids=frozenset(bank_ids),
                    )
                )
        return locks

    def get_active_exam_session(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None:
        current_time = now or utc_now()
        session = (
            ContestExamSession.objects.select_related("contest")
            .prefetch_related("contest__contest_problems__problem")
            .filter(
                user_id=user_id,
                finished_at__isnull=True,
                ends_at__gte=current_time,
                contest__is_active=True,
                contest__enforce_exam_window=True,
                contest__isolate_exam_session=True,
                contest__start_time__lte=current_time,
                contest__end_time__gte=current_time,
            )
            .order_by("ends_at", "id")
            .first()
        )
        if session is None:
            return None
        return _to_active_exam_session_dto(session)

    def activate_or_get_exam_session(
        self,
        user_id: int,
        problem_id: int,
        *,
        contest_id: int | None = None,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None:
        current_time = now or utc_now()
        existing = self.get_active_exam_session(user_id, now=current_time)
        if existing is not None:
            return existing

        qs = (
            ContestProblem.objects.for_problem(problem_id)
            .filter(
                contest__is_active=True,
                contest__enforce_exam_window=True,
                contest__isolate_exam_session=True,
                contest__start_time__lte=current_time,
                contest__end_time__gte=current_time,
            )
            .select_related("contest")
            .order_by("contest__end_time", "contest_id")
        )
        if contest_id is not None:
            qs = qs.filter(contest_id=contest_id)
        entry = qs.first()
        if entry is None:
            return None

        contest = entry.contest
        session, _ = ContestExamSession.objects.get_or_create(
            contest_id=contest.id,
            user_id=user_id,
            defaults={
                "started_at": current_time,
                "ends_at": contest.end_time,
            },
        )
        if session.finished_at is not None:
            return None
        # Keep ends_at synchronized if contest end_time was extended/shortened in Admin/Studio.
        if to_utc(session.ends_at) != to_utc(contest.end_time):
            session.ends_at = contest.end_time
            session.save(update_fields=["ends_at"])
        reloaded = (
            ContestExamSession.objects.select_related("contest")
            .prefetch_related("contest__contest_problems__problem")
            .get(id=session.id)
        )
        return _to_active_exam_session_dto(reloaded)

    def activate_exam_session_for_subsection(
        self,
        user_id: int,
        subsection_usage_key: str,
        *,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None:
        normalized = subsection_usage_key.strip()
        if not normalized:
            return None
        current_time = now or utc_now()
        existing = self.get_active_exam_session(user_id, now=current_time)
        if existing is not None:
            return existing

        contest = (
            Contest.objects.filter(
                bound_subsection_usage_key=normalized,
                is_active=True,
                enforce_exam_window=True,
                isolate_exam_session=True,
                start_time__lte=current_time,
                end_time__gte=current_time,
            )
            .order_by("end_time", "id")
            .first()
        )
        if contest is None:
            return None

        session, _ = ContestExamSession.objects.get_or_create(
            contest_id=contest.id,
            user_id=user_id,
            defaults={
                "started_at": current_time,
                "ends_at": contest.end_time,
            },
        )
        if session.finished_at is not None:
            return None
        if to_utc(session.ends_at) != to_utc(contest.end_time):
            session.ends_at = contest.end_time
            session.save(update_fields=["ends_at"])
        reloaded = (
            ContestExamSession.objects.select_related("contest")
            .prefetch_related("contest__contest_problems__problem")
            .get(id=session.id)
        )
        return _to_active_exam_session_dto(reloaded)

    def finish_exam_session(
        self,
        contest_id: int,
        user_id: int,
        *,
        now: datetime | None = None,
        reason: str = "MANUAL",
    ) -> ActiveExamSessionDTO | None:
        current_time = now or utc_now()
        session = (
            ContestExamSession.objects.select_related("contest")
            .prefetch_related("contest__contest_problems__problem")
            .filter(contest_id=contest_id, user_id=user_id)
            .first()
        )
        if session is None:
            return None
        if session.finished_at is None:
            session.finished_at = current_time
            session.finish_reason = reason
            session.save(update_fields=["finished_at", "finish_reason"])
        return _to_active_exam_session_dto(session)

    def record_tab_violation(
        self,
        contest_id: int,
        user_id: int,
        *,
        now: datetime | None = None,
        dedupe_seconds: int = 2,
    ) -> tuple[ActiveExamSessionDTO | None, bool]:
        current_time = to_utc(now or utc_now())
        was_recorded = False
        with transaction.atomic():
            session = (
                ContestExamSession.objects.select_for_update()
                .select_related("contest")
                .filter(contest_id=contest_id, user_id=user_id)
                .first()
            )
            if session is None:
                return (None, False)
            if session.finished_at is None:
                is_duplicate = (
                    session.last_violation_at is not None
                    and (current_time - to_utc(session.last_violation_at)).total_seconds()
                    < dedupe_seconds
                )
                if not is_duplicate:
                    session.tab_violation_count = int(session.tab_violation_count) + 1
                    session.last_violation_at = current_time
                    update_fields = ["tab_violation_count", "last_violation_at"]
                    if session.tab_violation_count >= int(session.contest.max_tab_switches):
                        session.finished_at = current_time
                        session.finish_reason = "TAB_VIOLATION"
                        update_fields.extend(["finished_at", "finish_reason"])
                    session.save(update_fields=update_fields)
                    was_recorded = True
            session_id = session.id

        reloaded = (
            ContestExamSession.objects.select_related("contest")
            .prefetch_related("contest__contest_problems__problem")
            .get(id=session_id)
        )
        return (_to_active_exam_session_dto(reloaded), was_recorded)

    def list_exam_sessions_for_contest(self, contest_id: int) -> list[ActiveExamSessionDTO]:
        sessions = (
            ContestExamSession.objects.select_related("contest")
            .prefetch_related("contest__contest_problems__problem")
            .filter(contest_id=contest_id)
            .order_by("-started_at", "-id")
        )
        return [_to_active_exam_session_dto(s) for s in sessions]

    def release_exam_session(self, contest_id: int, user_id: int) -> bool:
        deleted, _ = ContestExamSession.objects.filter(
            contest_id=contest_id,
            user_id=user_id,
        ).delete()
        return deleted > 0

    def list_contest_ids_for_problem(self, problem_id: int) -> list[int]:
        return list(
            ContestProblem.objects.for_problem(problem_id)
            .filter(contest__is_active=True)
            .values_list("contest_id", flat=True)
            .distinct()
        )


def _to_active_exam_session_dto(session: ContestExamSession) -> ActiveExamSessionDTO:
    contest = session.contest
    prob_ids: set[int] = set()
    bank_ids: set[int] = set()
    usage_keys: set[str] = set()
    for cp in contest.contest_problems.all():
        prob_ids.add(int(cp.problem_id))
        bank_id = getattr(cp.problem, "bank_problem_id", None)
        if bank_id is not None:
            bank_ids.add(int(bank_id))
        uk = getattr(cp.problem, "usage_key", None)
        if uk:
            usage_keys.add(str(uk))
    effective_ends = min(to_utc(session.ends_at), to_utc(contest.end_time))
    return ActiveExamSessionDTO(
        contest_id=contest.id,
        contest_title=contest.title,
        course_id=contest.course_id,
        user_id=int(session.user_id),
        started_at=session.started_at,
        ends_at=effective_ends,
        allowed_problem_ids=frozenset(prob_ids),
        allowed_bank_problem_ids=frozenset(bank_ids),
        finished_at=session.finished_at,
        bound_subsection_usage_key=contest.bound_subsection_usage_key,
        allowed_problem_usage_keys=frozenset(usage_keys),
        strict_tab_focus=bool(contest.strict_tab_focus),
        max_tab_switches=int(contest.max_tab_switches),
        tab_switch_grace_seconds=int(contest.tab_switch_grace_seconds),
        tab_violation_count=int(session.tab_violation_count),
        last_violation_at=session.last_violation_at,
        finish_reason=str(session.finish_reason or ""),
    )


def _to_submission_rows(qs: object) -> list[ContestSubmissionRowDTO]:
    rows: list[ContestSubmissionRowDTO] = []
    for sub in qs:  # type: ignore[attr-defined]
        run = sub.latest_grading_run
        if run is None:
            continue
        rows.append(
            ContestSubmissionRowDTO(
                submission_id=sub.id,
                problem_id=sub.problem_id,
                user_id=sub.user_id,
                submitted_at=sub.submitted_at,
                status=run.status,
                verdict=run.verdict,
                raw_score=run.raw_score,
            )
        )
    return rows


def _replace_problem_links(
    contest_id: int,
    entries: tuple[ContestProblemEntryInputDTO, ...],
) -> None:
    ContestProblem.objects.filter(contest_id=contest_id).delete()
    if not entries:
        return
    ContestProblem.objects.bulk_create(
        [
            ContestProblem(
                contest_id=contest_id,
                problem_id=entry.problem_id,
                alias=entry.alias.strip(),
                sort_order=entry.sort_order,
            )
            for entry in entries
        ]
    )
