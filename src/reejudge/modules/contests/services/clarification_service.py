from __future__ import annotations

from reejudge.core.errors.exceptions import InvalidPayloadError, ResourceNotFoundError
from reejudge.modules.contests.dtos.contest_dto import ContestDTO
from reejudge.modules.contests.dtos.contest_v2_dto import (
    AnswerClarificationInputDTO,
    ContestClarificationDTO,
    CreateClarificationInputDTO,
)
from reejudge.modules.contests.repositories.contest_repository import ContestRepository
from reejudge.modules.contests.repositories.contest_v2_repository import (
    ContestClarificationRepository,
)


class ClarificationService:
    def __init__(
        self,
        *,
        contest_repo: ContestRepository | None = None,
        clarification_repo: ContestClarificationRepository | None = None,
    ) -> None:
        self._contest_repo = contest_repo or ContestRepository()
        self._clar_repo = clarification_repo or ContestClarificationRepository()

    def resolve_course_id(self, contest_id: int) -> str:
        contest = self._contest_repo.get_by_id(contest_id)
        return contest.course_id if contest is not None else ""

    def list_for_learner(
        self,
        *,
        course_id: str,
        contest_id: int,
        user_id: int,
    ) -> list[ContestClarificationDTO]:
        self._require_contest(contest_id, course_id=course_id)
        return self._clar_repo.list_visible_to_user(contest_id, user_id)

    def list_for_staff(self, *, contest_id: int) -> list[ContestClarificationDTO]:
        self._require_contest(contest_id)
        return self._clar_repo.list_all_for_contest(contest_id)

    def ask_question(
        self,
        *,
        course_id: str,
        dto: CreateClarificationInputDTO,
    ) -> ContestClarificationDTO:
        contest = self._require_contest(dto.contest_id, course_id=course_id)
        _validate_problem_membership(contest, dto.problem_id)
        question = dto.question.strip()
        if not question:
            raise InvalidPayloadError("Clarification question must not be empty.")
        return self._clar_repo.create_question(
            CreateClarificationInputDTO(
                contest_id=dto.contest_id,
                author_user_id=dto.author_user_id,
                question=question,
                problem_id=dto.problem_id,
            )
        )

    def answer_clarification(
        self,
        dto: AnswerClarificationInputDTO,
    ) -> ContestClarificationDTO:
        self._require_contest(dto.contest_id)
        answer = dto.answer.strip()
        if not answer:
            raise InvalidPayloadError("Clarification answer must not be empty.")
        updated = self._clar_repo.answer_clarification(
            AnswerClarificationInputDTO(
                clarification_id=dto.clarification_id,
                contest_id=dto.contest_id,
                answered_by_user_id=dto.answered_by_user_id,
                answer=answer,
                is_broadcast=dto.is_broadcast,
            )
        )
        if updated is None:
            raise ResourceNotFoundError(
                "Contest clarification not found.",
                details={"clarification_id": dto.clarification_id},
            )
        return updated

    def broadcast_announcement(
        self,
        *,
        contest_id: int,
        actor_user_id: int,
        message: str,
        problem_id: int | None = None,
    ) -> ContestClarificationDTO:
        contest = self._require_contest(contest_id)
        _validate_problem_membership(contest, problem_id)
        cleaned = message.strip()
        if not cleaned:
            raise InvalidPayloadError("Announcement message must not be empty.")
        return self._clar_repo.create_announcement(
            contest_id=contest_id,
            actor_user_id=actor_user_id,
            message=cleaned,
            problem_id=problem_id,
        )

    def _require_contest(self, contest_id: int, *, course_id: str | None = None) -> ContestDTO:
        contest = self._contest_repo.get_by_id(contest_id)
        if contest is None or (course_id is not None and contest.course_id != course_id):
            raise ResourceNotFoundError(
                "Contest not found.",
                details={"contest_id": contest_id},
            )
        return contest


def _validate_problem_membership(contest: ContestDTO, problem_id: int | None) -> None:
    if problem_id is None:
        return
    if not any(p.problem_id == problem_id for p in contest.problems):
        raise InvalidPayloadError(
            "Problem does not belong to this contest.",
            details={"contest_id": contest.id, "problem_id": problem_id},
        )
