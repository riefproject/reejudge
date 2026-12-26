from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import DEFAULT_SCOREBOARD_CACHE_TTL_SECONDS
from reejudge.core.enums import LanguageCode, ScoringStyle
from reejudge.core.errors.exceptions import (
    InvalidLanguageError,
    InvalidPayloadError,
    ResourceNotFoundError,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.interfaces.broker_interface import ScoreboardCachePort
from reejudge.core.types import is_set
from reejudge.modules.contests.dtos.contest_dto import (
    ContestDTO,
    ContestProblemEntryInputDTO,
    CreateContestInputDTO,
    LeaderboardDTO,
    UpdateContestInputDTO,
)
from reejudge.modules.contests.dtos.contest_v2_dto import ContestVirtualSessionDTO
from reejudge.modules.contests.helpers.leaderboard_helper import (
    compute_leaderboard,
    leaderboard_from_cache_dict,
    resolve_scoreboard_view,
)
from reejudge.modules.contests.helpers.virtual_scoreboard_helper import (
    build_virtual_ghost_leaderboard,
)
from reejudge.modules.contests.repositories.contest_repository import ContestRepository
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


class ContestService:
    def __init__(
        self,
        *,
        contest_repo: ContestRepository | None = None,
        virtual_repo: ContestVirtualSessionRepository | None = None,
        problem_repo: ProblemConfigRepositoryPort | None = None,
        scoreboard_cache: ScoreboardCachePort | None = None,
    ) -> None:
        self._contest_repo = contest_repo or ContestRepository()
        self._virtual_repo = virtual_repo or ContestVirtualSessionRepository()
        self._problem_repo: ProblemConfigRepositoryPort = (
            problem_repo if problem_repo is not None else ProblemConfigRepository()
        )
        self._scoreboard_cache = scoreboard_cache

    def list_course_contests(self, course_id: str) -> list[ContestDTO]:
        return self._contest_repo.list_for_course(course_id)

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
        _validate_contest_params(
            style=dto.style,
            start_time=dto.start_time,
            end_time=dto.end_time,
            freeze_time=dto.freeze_time,
            penalty_minutes=dto.wrong_submission_penalty_minutes,
            allowed_languages=dto.allowed_languages,
        )
        self._validate_contest_problems(dto.course_id, dto.problems)
        created = self._contest_repo.create_contest(dto)
        self._safe_invalidate_cache(created.id)
        return created

    def update_contest(self, contest_id: int, dto: UpdateContestInputDTO) -> ContestDTO:
        current = self.get_contest(contest_id)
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
        _validate_contest_params(
            style=style,
            start_time=start_time,
            end_time=end_time,
            freeze_time=freeze_time,
            penalty_minutes=penalty,
            allowed_languages=allowed_languages,
        )
        if is_set(dto.problems):
            self._validate_contest_problems(current.course_id, dto.problems)

        updated = self._contest_repo.update_contest(contest_id, dto)
        if updated is None:
            raise ResourceNotFoundError(
                "Contest not found.",
                details={"contest_id": contest_id},
            )
        self._safe_invalidate_cache(updated.id)
        return updated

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


def _validate_contest_params(
    *,
    style: str,
    start_time: datetime,
    end_time: datetime,
    freeze_time: datetime | None,
    penalty_minutes: int,
    allowed_languages: tuple[str, ...] = (),
) -> None:
    if style not in _VALID_STYLES:
        raise InvalidPayloadError(
            "Contest style must be ICPC or IOI.",
            details={"style": style},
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
