from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS
from reejudge.core.enums import LanguageCode, ScoreboardVisibility, ScoringStyle
from reejudge.core.errors.exceptions import (
    ConflictError,
    ContestNotStartedError,
    HostCapabilityUnavailableError,
    InvalidLanguageError,
    InvalidPayloadError,
    ResourceNotFoundError,
    ScoreboardHiddenError,
)
from reejudge.core.helpers.time_helper import to_utc, utc_now
from reejudge.core.interfaces.broker_interface import ScoreboardCachePort
from reejudge.core.interfaces.contest_context_interface import ActiveExamSessionDTO
from reejudge.core.types import UNSET, is_set
from reejudge.modules.contests.dtos.contest_dto import (
    ContestDTO,
    ContestProblemEntryInputDTO,
    CourseSubsectionSummaryDTO,
    CreateContestInputDTO,
    ExamSessionAdminItemDTO,
    LeaderboardDTO,
    UpdateContestInputDTO,
)
from reejudge.modules.contests.dtos.contest_v2_dto import ContestVirtualSessionDTO
from reejudge.modules.contests.helpers.leaderboard_helper import (
    compute_leaderboard,
    leaderboard_from_cache_dict,
    resolve_scoreboard_view,
)
from reejudge.modules.contests.helpers.subsection_binding_helper import (
    build_synced_problem_entries,
    is_scoreboard_hidden_for_learner,
)
from reejudge.modules.contests.helpers.virtual_scoreboard_helper import (
    build_virtual_ghost_leaderboard,
)
from reejudge.modules.contests.interfaces import (
    CourseSubsectionSyncPort,
    SubsectionSnapshotDTO,
    get_subsection_sync_store,
)
from reejudge.modules.contests.repositories.contest_repository import (
    ContestDeadlineResolver,
    ContestRepository,
)
from reejudge.modules.contests.repositories.contest_v2_repository import (
    ContestVirtualSessionRepository,
    mark_contest_unfrozen,
)
from reejudge.modules.problems.interfaces.deadline_interface import ProblemConfigRepositoryPort
from reejudge.modules.problems.repositories.problem_config_repository import (
    ProblemConfigRepository,
)

logger = logging.getLogger(__name__)
_VALID_STYLES = frozenset({ScoringStyle.ICPC.value, ScoringStyle.IOI.value})
_VALID_LANGUAGES = frozenset(lang.value for lang in LanguageCode)
_VALID_VISIBILITIES = frozenset(v.value for v in ScoreboardVisibility)


class ContestService:
    def __init__(
        self,
        *,
        contest_repo: ContestRepository | None = None,
        virtual_repo: ContestVirtualSessionRepository | None = None,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        scoreboard_cache: ScoreboardCachePort | None = None,
        subsection_sync_store: CourseSubsectionSyncPort | None = None,
    ) -> None:
        self._contest_repo = contest_repo or ContestRepository()
        self._virtual_repo = virtual_repo or ContestVirtualSessionRepository()
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._scoreboard_cache = scoreboard_cache
        self._subsection_sync_store = (
            subsection_sync_store
            if subsection_sync_store is not None
            else (get_subsection_sync_store() if contest_repo is None else None)
        )

    def list_course_contests(
        self,
        course_id: str,
        *,
        is_staff: bool = True,
        now: datetime | None = None,
    ) -> list[ContestDTO]:
        contests = self._contest_repo.list_for_course(course_id)
        if is_staff:
            return contests
        current_time = to_utc(now or utc_now())
        sanitized: list[ContestDTO] = []
        for contest in contests:
            if contest.enforce_exam_window and current_time < to_utc(contest.start_time):
                sanitized.append(replace(contest, problems=()))
            else:
                sanitized.append(contest)
        return sanitized

    def list_course_subsections(self, course_id: str) -> list[CourseSubsectionSummaryDTO]:
        if self._subsection_sync_store is None:
            return []
        snapshots = self._subsection_sync_store.list_course_subsections(course_id)
        bound_by_key = {
            c.bound_subsection_usage_key: c
            for c in self._contest_repo.list_bound_for_course(course_id)
            if c.bound_subsection_usage_key
        }
        summaries: list[CourseSubsectionSummaryDTO] = []
        for snap in snapshots:
            problem_ids = self._resolve_problem_ids_for_usage_keys(
                course_id,
                snap.problem_usage_keys,
            )
            bound = bound_by_key.get(snap.usage_key)
            summaries.append(
                CourseSubsectionSummaryDTO(
                    usage_key=snap.usage_key,
                    course_id=snap.course_id,
                    chapter_title=snap.chapter_title,
                    display_name=snap.display_name,
                    format=snap.format,
                    graded=snap.graded,
                    start=snap.start,
                    due=snap.due,
                    is_time_limited=snap.is_time_limited,
                    default_time_limit_minutes=snap.default_time_limit_minutes,
                    is_proctored_exam=snap.is_proctored_exam,
                    is_practice_exam=snap.is_practice_exam,
                    hide_after_due=snap.hide_after_due,
                    is_exam_like=snap.is_exam_like,
                    exam_signals=snap.exam_signals,
                    problem_ids=tuple(problem_ids),
                    bound_contest_id=bound.id if bound is not None else None,
                    bound_contest_title=bound.title if bound is not None else None,
                )
            )
        return summaries

    def get_contest(self, contest_id: int) -> ContestDTO:
        contest = self._contest_repo.get_by_id(contest_id)
        if contest is None:
            raise ResourceNotFoundError(
                "Contest not found.",
                details={"contest_id": contest_id},
            )
        return contest

    def resolve_course_id(self, contest_id: int) -> str:
        contest = self._contest_repo.get_by_id(contest_id)
        return contest.course_id if contest is not None else ""

    def create_contest(self, dto: CreateContestInputDTO) -> ContestDTO:
        bound_key = (dto.bound_subsection_usage_key or "").strip() or None
        snapshot: SubsectionSnapshotDTO | None = None
        if bound_key is not None:
            self._ensure_subsection_not_bound(bound_key, exclude_contest_id=None)
            snapshot = self._require_subsection_snapshot(dto.course_id, bound_key)

        start_time = dto.start_time or (snapshot.start if snapshot is not None else None)
        end_time = dto.end_time or (snapshot.due if snapshot is not None else None)
        if start_time is None or end_time is None:
            raise InvalidPayloadError(
                "Contest start_time and end_time are required "
                "(or set start and due on the bound Studio subsection).",
                details={"bound_subsection_usage_key": bound_key},
            )

        enforce_exam_window = (
            dto.enforce_exam_window
            if dto.enforce_exam_window is not None
            else (bound_key is not None)
        )
        isolate_exam_session = (
            dto.isolate_exam_session
            if dto.isolate_exam_session is not None
            else enforce_exam_window
        )
        strict_tab_focus = bool(dto.strict_tab_focus)
        allow_custom_run_override = dto.allow_custom_run_override
        if strict_tab_focus and allow_custom_run_override is None:
            allow_custom_run_override = True
        _validate_contest_params(
            style=dto.style,
            start_time=start_time,
            end_time=end_time,
            freeze_time=dto.freeze_time,
            penalty_minutes=dto.wrong_submission_penalty_minutes,
            allowed_languages=dto.allowed_languages,
            scoreboard_visibility=dto.scoreboard_visibility,
            enforce_exam_window=enforce_exam_window,
            isolate_exam_session=isolate_exam_session,
            strict_tab_focus=strict_tab_focus,
            max_tab_switches=dto.max_tab_switches,
            tab_switch_grace_seconds=dto.tab_switch_grace_seconds,
            allow_virtual=dto.allow_virtual,
        )

        problems = dto.problems
        if bound_key is not None and not problems and snapshot is not None:
            problem_ids = self._resolve_problem_ids_for_usage_keys(
                dto.course_id,
                snapshot.problem_usage_keys,
            )
            problems = build_synced_problem_entries(problem_ids)
        self._validate_contest_problems(dto.course_id, problems)

        resolved_dto = replace(
            dto,
            start_time=start_time,
            end_time=end_time,
            bound_subsection_usage_key=bound_key,
            enforce_exam_window=enforce_exam_window,
            isolate_exam_session=isolate_exam_session,
            strict_tab_focus=strict_tab_focus,
            allow_custom_run_override=allow_custom_run_override,
            problems=problems,
        )
        created = self._contest_repo.create_contest(resolved_dto)
        if bound_key is not None and self._schedule_differs_from_snapshot(
            start_time, end_time, snapshot
        ):
            self._push_schedule_to_studio(
                bound_key,
                start=start_time,
                due=end_time,
                user_id=dto.actor_user_id,
            )
        self._safe_invalidate_cache(created.id)
        return created

    def update_contest(self, contest_id: int, dto: UpdateContestInputDTO) -> ContestDTO:
        current = self.get_contest(contest_id)
        bound_key = current.bound_subsection_usage_key
        newly_bound = False
        snapshot: SubsectionSnapshotDTO | None = None
        if is_set(dto.bound_subsection_usage_key):
            raw_bound = dto.bound_subsection_usage_key
            bound_key = (raw_bound or "").strip() or None
            if bound_key != current.bound_subsection_usage_key and bound_key is not None:
                newly_bound = True
                self._ensure_subsection_not_bound(bound_key, exclude_contest_id=contest_id)
                snapshot = self._require_subsection_snapshot(current.course_id, bound_key)

        style = dto.style if is_set(dto.style) else current.style
        start_time = dto.start_time if is_set(dto.start_time) else current.start_time
        end_time = dto.end_time if is_set(dto.end_time) else current.end_time
        freeze_time = dto.freeze_time if is_set(dto.freeze_time) else current.freeze_time
        penalty = (
            dto.wrong_submission_penalty_minutes
            if is_set(dto.wrong_submission_penalty_minutes)
            else current.wrong_submission_penalty_minutes
        )
        allowed_languages = (
            dto.allowed_languages if is_set(dto.allowed_languages) else current.allowed_languages
        )
        scoreboard_visibility = (
            dto.scoreboard_visibility
            if is_set(dto.scoreboard_visibility)
            else current.scoreboard_visibility
        )
        enforce_exam_window = (
            dto.enforce_exam_window
            if is_set(dto.enforce_exam_window)
            else (True if newly_bound else current.enforce_exam_window)
        )
        isolate_exam_session = (
            dto.isolate_exam_session
            if is_set(dto.isolate_exam_session)
            else (
                False
                if not enforce_exam_window
                else (True if newly_bound else current.isolate_exam_session)
            )
        )
        strict_tab_focus = (
            dto.strict_tab_focus
            if is_set(dto.strict_tab_focus)
            else (False if not isolate_exam_session else current.strict_tab_focus)
        )
        max_tab_switches = (
            dto.max_tab_switches if is_set(dto.max_tab_switches) else current.max_tab_switches
        )
        tab_switch_grace_seconds = (
            dto.tab_switch_grace_seconds
            if is_set(dto.tab_switch_grace_seconds)
            else current.tab_switch_grace_seconds
        )
        strict_newly_enabled = strict_tab_focus and not current.strict_tab_focus
        allow_custom_run_override_update: object = dto.allow_custom_run_override
        if (
            strict_newly_enabled
            and not is_set(dto.allow_custom_run_override)
            and current.allow_custom_run_override is None
        ):
            allow_custom_run_override_update = True
        allow_virtual = (
            dto.allow_virtual
            if is_set(dto.allow_virtual)
            else (False if newly_bound and enforce_exam_window else current.allow_virtual)
        )

        _validate_contest_params(
            style=style,
            start_time=start_time,
            end_time=end_time,
            freeze_time=freeze_time,
            penalty_minutes=penalty,
            allowed_languages=allowed_languages,
            scoreboard_visibility=scoreboard_visibility,
            enforce_exam_window=enforce_exam_window,
            isolate_exam_session=isolate_exam_session,
            strict_tab_focus=strict_tab_focus,
            max_tab_switches=max_tab_switches,
            tab_switch_grace_seconds=tab_switch_grace_seconds,
            allow_virtual=allow_virtual,
        )

        problems_update = dto.problems
        if newly_bound and not is_set(dto.problems) and snapshot is not None:
            problem_ids = self._resolve_problem_ids_for_usage_keys(
                current.course_id,
                snapshot.problem_usage_keys,
            )
            problems_update = build_synced_problem_entries(problem_ids, current.problems)
        if is_set(problems_update):
            self._validate_contest_problems(current.course_id, problems_update)

        resolved_dto = replace(
            dto,
            bound_subsection_usage_key=(
                bound_key if is_set(dto.bound_subsection_usage_key) else UNSET
            ),
            enforce_exam_window=(
                enforce_exam_window if is_set(dto.enforce_exam_window) or newly_bound else UNSET
            ),
            isolate_exam_session=(
                isolate_exam_session
                if is_set(dto.isolate_exam_session)
                or newly_bound
                or (not enforce_exam_window and current.isolate_exam_session)
                else UNSET
            ),
            strict_tab_focus=(
                strict_tab_focus
                if is_set(dto.strict_tab_focus)
                or (not isolate_exam_session and current.strict_tab_focus)
                else UNSET
            ),
            allow_custom_run_override=allow_custom_run_override_update,  # type: ignore[arg-type]
            allow_virtual=(
                allow_virtual
                if is_set(dto.allow_virtual) or (newly_bound and enforce_exam_window)
                else UNSET
            ),
            problems=problems_update,
        )
        updated = self._contest_repo.update_contest(contest_id, resolved_dto)
        if updated is None:
            raise ResourceNotFoundError(
                "Contest not found.",
                details={"contest_id": contest_id},
            )
        schedule_changed = to_utc(updated.start_time) != to_utc(current.start_time) or to_utc(
            updated.end_time
        ) != to_utc(current.end_time)
        if updated.bound_subsection_usage_key and (
            schedule_changed
            or (
                newly_bound
                and self._schedule_differs_from_snapshot(
                    updated.start_time, updated.end_time, snapshot
                )
            )
        ):
            self._push_schedule_to_studio(
                updated.bound_subsection_usage_key,
                start=updated.start_time,
                due=updated.end_time,
                user_id=dto.actor_user_id,
            )
        self._safe_invalidate_cache(updated.id)
        return updated

    def sync_bound_subsection(self, contest_id: int) -> ContestDTO:
        contest = self.get_contest(contest_id)
        if not contest.bound_subsection_usage_key:
            raise InvalidPayloadError(
                "Contest is not bound to any Open edX subsection.",
                details={"contest_id": contest_id},
            )
        if self._subsection_sync_store is None:
            raise HostCapabilityUnavailableError(
                "Host does not support courseware subsection sync.",
                details={"capability": "subsection_sync", "contest_id": contest_id},
            )
        return self._apply_studio_snapshot_to_contest(contest)

    def sync_course_bound_contests(self, course_id: str) -> list[ContestDTO]:
        if self._subsection_sync_store is None:
            return []
        synced: list[ContestDTO] = []
        for contest in self._contest_repo.list_bound_for_course(course_id):
            if not contest.is_active or not contest.bound_subsection_usage_key:
                continue
            try:
                synced.append(self._apply_studio_snapshot_to_contest(contest))
            except Exception:
                logger.warning(
                    "Failed syncing bound contest_id=%s from Studio subsection %s",
                    contest.id,
                    contest.bound_subsection_usage_key,
                    exc_info=True,
                )
        return synced

    def start_virtual_session(
        self,
        *,
        course_id: str,
        contest_id: int,
        user_id: int,
        now: datetime | None = None,
    ) -> ContestVirtualSessionDTO:
        contest = self._require_course_contest(course_id, contest_id)
        if not contest.allow_virtual:
            raise InvalidPayloadError(
                "Virtual contest mode is not enabled for this contest.",
                details={"contest_id": contest_id},
            )
        current_time = now or utc_now()
        if current_time < contest.end_time:
            raise InvalidPayloadError(
                "Virtual contest can only be started after the official contest ends.",
                details={"contest_id": contest_id},
            )
        duration = contest.end_time - contest.start_time
        session, _ = self._virtual_repo.get_or_create_session(
            contest_id=contest.id,
            user_id=user_id,
            started_at=current_time,
            ends_at=current_time + duration,
        )
        return session

    def get_my_virtual_session(
        self,
        *,
        course_id: str,
        contest_id: int,
        user_id: int,
    ) -> ContestVirtualSessionDTO:
        self._require_course_contest(course_id, contest_id)
        session = self._virtual_repo.get_for_user(contest_id, user_id)
        if session is None:
            raise ResourceNotFoundError(
                "Virtual contest session not found for current user.",
                details={"contest_id": contest_id},
            )
        return session

    def get_my_active_exam_session(
        self,
        *,
        user_id: int,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO | None:
        return ContestDeadlineResolver().get_active_exam_session(user_id, now=now)

    def finish_my_exam_session(
        self,
        *,
        course_id: str,
        contest_id: int,
        user_id: int,
        now: datetime | None = None,
    ) -> ActiveExamSessionDTO:
        contest = self._require_course_contest(course_id, contest_id)
        current_time = now or utc_now()
        resolver = ContestDeadlineResolver()
        session = resolver.finish_exam_session(contest.id, user_id, now=current_time)
        if session is None:
            # Create-and-finish cleanly so learners can mark exam finished even if they
            # opened only the contest overview before deciding to finish.
            if not contest.enforce_exam_window or current_time < to_utc(contest.start_time):
                raise InvalidPayloadError(
                    "No active exam session to finish for this contest.",
                    details={"contest_id": contest.id},
                )
            if contest.problems:
                resolver.activate_or_get_exam_session(
                    user_id,
                    contest.problems[0].problem_id,
                    contest_id=contest.id,
                    now=current_time,
                )
            session = resolver.finish_exam_session(contest.id, user_id, now=current_time)
            if session is None:
                raise ResourceNotFoundError(
                    "Exam session not found for current user.",
                    details={"contest_id": contest.id},
                )
        return session

    def record_my_tab_violation(
        self,
        *,
        course_id: str,
        contest_id: int,
        user_id: int,
        now: datetime | None = None,
    ) -> tuple[ActiveExamSessionDTO, bool]:
        contest = self._require_course_contest(course_id, contest_id)
        if not contest.strict_tab_focus:
            raise InvalidPayloadError(
                "Strict tab focus is not enabled for this contest.",
                details={"contest_id": contest.id},
            )
        current_time = to_utc(now or utc_now())
        resolver = ContestDeadlineResolver()
        session, recorded = resolver.record_tab_violation(
            contest.id,
            user_id,
            now=current_time,
        )
        if session is None:
            if not (to_utc(contest.start_time) <= current_time <= to_utc(contest.end_time)):
                raise InvalidPayloadError(
                    "No active exam session for this contest.",
                    details={"contest_id": contest.id},
                )
            if contest.problems:
                resolver.activate_or_get_exam_session(
                    user_id,
                    contest.problems[0].problem_id,
                    contest_id=contest.id,
                    now=current_time,
                )
            elif contest.bound_subsection_usage_key:
                resolver.activate_exam_session_for_subsection(
                    user_id,
                    contest.bound_subsection_usage_key,
                    now=current_time,
                )
            session, recorded = resolver.record_tab_violation(
                contest.id,
                user_id,
                now=current_time,
            )
            if session is None:
                raise ResourceNotFoundError(
                    "Exam session not found for current user.",
                    details={"contest_id": contest.id},
                )
        return (session, recorded)

    def list_contest_exam_sessions(self, contest_id: int) -> list[ExamSessionAdminItemDTO]:
        self.get_contest(contest_id)
        sessions = ContestDeadlineResolver().list_exam_sessions_for_contest(contest_id)
        identities = self._contest_repo.resolve_participant_identities(
            {s.user_id for s in sessions}
        )
        items: list[ExamSessionAdminItemDTO] = []
        for s in sessions:
            username, display_name = identities.get(s.user_id, ("", ""))
            items.append(
                ExamSessionAdminItemDTO(
                    contest_id=s.contest_id,
                    contest_title=s.contest_title,
                    course_id=s.course_id,
                    user_id=s.user_id,
                    username=username,
                    participant_name=display_name,
                    started_at=s.started_at,
                    ends_at=s.ends_at,
                    finished_at=s.finished_at,
                    strict_tab_focus=s.strict_tab_focus,
                    max_tab_switches=s.max_tab_switches,
                    tab_switch_grace_seconds=s.tab_switch_grace_seconds,
                    tab_violation_count=s.tab_violation_count,
                    last_violation_at=s.last_violation_at,
                    finish_reason=s.finish_reason,
                )
            )
        return items

    def release_user_exam_session(
        self,
        *,
        contest_id: int,
        user_id: int,
    ) -> bool:
        self.get_contest(contest_id)
        return ContestDeadlineResolver().release_exam_session(contest_id, user_id)

    def get_leaderboard(
        self,
        *,
        course_id: str,
        contest_id: int,
        is_staff: bool,
        now: datetime | None = None,
        mode: str = "OFFICIAL",
        user_id: int | None = None,
    ) -> LeaderboardDTO:
        contest = self._require_course_contest(course_id, contest_id)
        current_time = now or utc_now()

        if (
            not is_staff
            and contest.enforce_exam_window
            and to_utc(current_time) < to_utc(contest.start_time)
        ):
            raise ContestNotStartedError(
                "This exam contest has not started yet.",
                details={
                    "contest_id": contest.id,
                    "contest_title": contest.title,
                    "start_time": contest.start_time.isoformat(),
                    "end_time": contest.end_time.isoformat(),
                },
            )

        if not is_staff and is_scoreboard_hidden_for_learner(
            visibility=contest.scoreboard_visibility,
            end_time=contest.end_time,
            unfrozen_at=contest.unfrozen_at,
            now=current_time,
        ):
            raise ScoreboardHiddenError(
                "Scoreboard is hidden for participants.",
                details={
                    "contest_id": contest.id,
                    "scoreboard_visibility": contest.scoreboard_visibility,
                },
            )

        if mode.upper() == "VIRTUAL":
            if user_id is None:
                raise InvalidPayloadError("User identity is required for virtual leaderboard.")
            session = self.get_my_virtual_session(
                course_id=course_id,
                contest_id=contest_id,
                user_id=user_id,
            )
            official = self._contest_repo.list_contest_submissions_for_leaderboard(contest)
            virtual_subs = self._contest_repo.list_user_submissions_in_window(
                contest,
                user_id=user_id,
                start_at=session.started_at,
                end_at=session.ends_at,
            )
            board = build_virtual_ghost_leaderboard(
                contest=contest,
                official_submissions=official,
                virtual_session=session,
                virtual_submissions=virtual_subs,
                now=current_time,
            )
            return self._enrich_participant_identities(board)
        view = resolve_scoreboard_view(
            freeze_time=contest.freeze_time,
            now=current_time,
            is_staff=is_staff,
            unfrozen_at=contest.unfrozen_at,
        )

        cache = self._resolve_cache()
        cached_raw = cache.get_scoreboard(contest.id, view)
        if cached_raw is not None:
            cached_board = leaderboard_from_cache_dict(cached_raw)
            if any(not row.username for row in cached_board.rows):
                return self._enrich_participant_identities(cached_board)
            return cached_board

        submissions = self._contest_repo.list_contest_submissions_for_leaderboard(contest)
        leaderboard = compute_leaderboard(
            contest=contest,
            submissions=submissions,
            view=view,
            now=current_time,
        )
        leaderboard = self._enrich_participant_identities(leaderboard)
        cache.set_scoreboard(
            contest.id,
            view,
            leaderboard.to_cache_dict(),
            ttl_sec=DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS,
        )
        return leaderboard

    def _enrich_participant_identities(self, board: LeaderboardDTO) -> LeaderboardDTO:
        if not board.rows:
            return board
        resolver = getattr(self._contest_repo, "resolve_participant_identities", None)
        if not callable(resolver):
            return board
        identities = resolver({row.user_id for row in board.rows})
        if not identities:
            return board
        enriched_rows = tuple(
            replace(
                row,
                username=identities[row.user_id][0],
                participant_name=identities[row.user_id][1],
            )
            if row.user_id in identities
            else row
            for row in board.rows
        )
        return replace(board, rows=enriched_rows)

    def unfreeze_contest(
        self,
        contest_id: int,
        *,
        now: datetime | None = None,
    ) -> ContestDTO:
        self.get_contest(contest_id)
        mark_contest_unfrozen(contest_id, now or utc_now())
        self._safe_invalidate_cache(contest_id)
        return self.get_contest(contest_id)

    def _require_course_contest(self, course_id: str, contest_id: int) -> ContestDTO:
        contest = self.get_contest(contest_id)
        if contest.course_id != course_id:
            raise ResourceNotFoundError(
                "Contest not found in this course.",
                details={"course_id": course_id, "contest_id": contest_id},
            )
        return contest

    def _validate_contest_problems(
        self,
        course_id: str,
        entries: tuple[ContestProblemEntryInputDTO, ...],
    ) -> None:
        seen_ids: set[int] = set()
        seen_aliases: set[str] = set()
        for entry in entries:
            alias = entry.alias.strip()
            if not alias:
                raise InvalidPayloadError("Contest problem alias must not be empty.")
            if entry.problem_id in seen_ids:
                raise InvalidPayloadError(
                    "Duplicate problem_id in contest problem list.",
                    details={"problem_id": entry.problem_id},
                )
            if alias in seen_aliases:
                raise InvalidPayloadError(
                    "Duplicate alias in contest problem list.",
                    details={"alias": alias},
                )
            seen_ids.add(entry.problem_id)
            seen_aliases.add(alias)

            problem = self._problem_repo.get_by_id(entry.problem_id)
            if problem is None or problem.course_id != course_id:
                raise InvalidPayloadError(
                    "Contest problem does not belong to this course.",
                    details={"problem_id": entry.problem_id, "course_id": course_id},
                )

    def _resolve_cache(self) -> ScoreboardCachePort:
        if self._scoreboard_cache is not None:
            return self._scoreboard_cache
        return RedisStreamsBrokerClient()

    def _safe_invalidate_cache(self, contest_id: int) -> None:
        try:
            self._resolve_cache().invalidate_scoreboard(contest_id)
        except Exception:
            logger.warning("Failed invalidating scoreboard cache contest_id=%s", contest_id)

    def _ensure_subsection_not_bound(
        self,
        subsection_usage_key: str,
        *,
        exclude_contest_id: int | None,
    ) -> None:
        existing = self._contest_repo.get_by_bound_subsection(subsection_usage_key)
        if existing is not None and existing.id != exclude_contest_id:
            raise ConflictError(
                "This subsection is already bound to another contest.",
                details={
                    "bound_subsection_usage_key": subsection_usage_key,
                    "existing_contest_id": existing.id,
                },
            )

    def _require_subsection_snapshot(
        self,
        course_id: str,
        subsection_usage_key: str,
    ) -> SubsectionSnapshotDTO | None:
        if self._subsection_sync_store is None:
            raise HostCapabilityUnavailableError(
                "Host does not support courseware subsection binding.",
                details={
                    "capability": "subsection_sync",
                    "bound_subsection_usage_key": subsection_usage_key,
                },
            )
        snapshot = self._subsection_sync_store.get_subsection_snapshot(subsection_usage_key)
        if snapshot is None:
            raise ResourceNotFoundError(
                "Open edX subsection not found.",
                details={"bound_subsection_usage_key": subsection_usage_key},
            )
        if snapshot.course_id != course_id:
            raise InvalidPayloadError(
                "Bound subsection does not belong to this course.",
                details={
                    "bound_subsection_usage_key": subsection_usage_key,
                    "course_id": course_id,
                },
            )
        return snapshot

    def _resolve_problem_ids_for_usage_keys(
        self,
        course_id: str,
        usage_keys: tuple[str, ...],
    ) -> list[int]:
        ids: list[int] = []
        for uk in usage_keys:
            problem = self._problem_repo.get_by_usage_key(uk)
            if problem is not None and problem.course_id == course_id:
                ids.append(problem.id)
        return ids

    def _schedule_differs_from_snapshot(
        self,
        start_time: datetime,
        end_time: datetime,
        snapshot: SubsectionSnapshotDTO | None,
    ) -> bool:
        if snapshot is None:
            return True
        if snapshot.start is None or snapshot.due is None:
            return True
        return to_utc(snapshot.start) != to_utc(start_time) or to_utc(snapshot.due) != to_utc(
            end_time
        )

    def _push_schedule_to_studio(
        self,
        subsection_usage_key: str,
        *,
        start: datetime,
        due: datetime,
        user_id: int | None,
    ) -> None:
        if self._subsection_sync_store is None:
            return
        try:
            self._subsection_sync_store.update_subsection_schedule(
                subsection_usage_key,
                start=to_utc(start),
                due=to_utc(due),
                user_id=user_id,
            )
        except Exception:
            logger.warning(
                "Failed pushing contest schedule to Studio subsection %s",
                subsection_usage_key,
                exc_info=True,
            )

    def _apply_studio_snapshot_to_contest(self, contest: ContestDTO) -> ContestDTO:
        if self._subsection_sync_store is None or not contest.bound_subsection_usage_key:
            return contest
        snapshot = self._subsection_sync_store.get_subsection_snapshot(
            contest.bound_subsection_usage_key
        )
        if snapshot is None:
            logger.warning(
                "Bound Studio subsection %s not found during sync for contest_id=%s",
                contest.bound_subsection_usage_key,
                contest.id,
            )
            return contest

        new_start = contest.start_time
        new_end = contest.end_time
        new_freeze = contest.freeze_time
        schedule_update = False

        if snapshot.start is not None and snapshot.due is not None:
            snap_start = to_utc(snapshot.start)
            snap_due = to_utc(snapshot.due)
            if snap_due > snap_start and (
                snap_start != to_utc(contest.start_time) or snap_due != to_utc(contest.end_time)
            ):
                new_start = snap_start
                new_end = snap_due
                schedule_update = True
                if new_freeze is not None and not (new_start < to_utc(new_freeze) <= new_end):
                    new_freeze = None
        elif snapshot.due is None:
            logger.info(
                "Skipping schedule sync for contest_id=%s because Studio subsection due is None",
                contest.id,
            )

        problem_ids = self._resolve_problem_ids_for_usage_keys(
            contest.course_id,
            snapshot.problem_usage_keys,
        )
        synced_entries = build_synced_problem_entries(problem_ids, contest.problems)
        current_entries = tuple(
            ContestProblemEntryInputDTO(
                problem_id=p.problem_id,
                alias=p.alias,
                sort_order=p.sort_order,
            )
            for p in contest.problems
        )
        problems_changed = synced_entries != current_entries

        if not schedule_update and not problems_changed:
            return contest

        patch = UpdateContestInputDTO(
            start_time=new_start if schedule_update else UNSET,
            end_time=new_end if schedule_update else UNSET,
            freeze_time=new_freeze if schedule_update else UNSET,
            problems=synced_entries if problems_changed else UNSET,
        )
        updated = self._contest_repo.update_contest(contest.id, patch)
        if updated is None:
            return contest
        self._safe_invalidate_cache(updated.id)
        return updated


def _validate_contest_params(
    *,
    style: str,
    start_time: datetime,
    end_time: datetime,
    freeze_time: datetime | None,
    penalty_minutes: int,
    allowed_languages: tuple[str, ...] = (),
    scoreboard_visibility: str = ScoreboardVisibility.PUBLIC.value,
    enforce_exam_window: bool = False,
    isolate_exam_session: bool = False,
    strict_tab_focus: bool = False,
    max_tab_switches: int = 3,
    tab_switch_grace_seconds: int = 5,
    allow_virtual: bool = False,
) -> None:
    if style not in _VALID_STYLES:
        raise InvalidPayloadError(
            "Contest style must be ICPC or IOI.",
            details={"style": style},
        )
    if scoreboard_visibility not in _VALID_VISIBILITIES:
        raise InvalidPayloadError(
            "scoreboard_visibility must be PUBLIC, AFTER_END, or STAFF_ONLY.",
            details={"scoreboard_visibility": scoreboard_visibility},
        )
    if enforce_exam_window and allow_virtual:
        raise InvalidPayloadError(
            "Virtual contest mode cannot be enabled on an exam-enforced synchronous contest.",
            details={"enforce_exam_window": True, "allow_virtual": True},
        )
    if isolate_exam_session and not enforce_exam_window:
        raise InvalidPayloadError(
            "isolate_exam_session requires enforce_exam_window to be enabled.",
            details={"isolate_exam_session": True, "enforce_exam_window": False},
        )
    if strict_tab_focus and not isolate_exam_session:
        raise InvalidPayloadError(
            "strict_tab_focus requires isolate_exam_session to be enabled.",
            details={"strict_tab_focus": True, "isolate_exam_session": False},
        )
    if not (1 <= max_tab_switches <= 10):
        raise InvalidPayloadError(
            "max_tab_switches must be between 1 and 10.",
            details={"field": "max_tab_switches", "value": max_tab_switches},
        )
    if not (3 <= tab_switch_grace_seconds <= 30):
        raise InvalidPayloadError(
            "tab_switch_grace_seconds must be between 3 and 30.",
            details={"field": "tab_switch_grace_seconds", "value": tab_switch_grace_seconds},
        )
    if end_time <= start_time:
        raise InvalidPayloadError("Contest end_time must be after start_time.")
    if freeze_time is not None and not (start_time < freeze_time <= end_time):
        raise InvalidPayloadError("Contest freeze_time must lie between start_time and end_time.")
    if penalty_minutes < 0:
        raise InvalidPayloadError("wrong_submission_penalty_minutes must be >= 0.")
    if allowed_languages:
        invalid = sorted({lang for lang in allowed_languages if lang not in _VALID_LANGUAGES})
        if invalid:
            raise InvalidLanguageError(
                "One or more programming languages are not supported.",
                details={"field": "allowed_languages", "invalid_languages": invalid},
            )
