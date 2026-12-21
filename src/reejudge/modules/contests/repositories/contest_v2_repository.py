from __future__ import annotations

from datetime import datetime

from django.db import IntegrityError, transaction

from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.contests.dtos.contest_v2_dto import (
    AnswerClarificationInputDTO,
    ContestClarificationDTO,
    ContestVirtualSessionDTO,
    CreateClarificationInputDTO,
)
from reejudge.modules.contests.models.contest_clarification_model import ContestClarification
from reejudge.modules.contests.models.contest_model import Contest
from reejudge.modules.contests.models.contest_virtual_session_model import ContestVirtualSession


def _to_virtual_session_dto(session: ContestVirtualSession) -> ContestVirtualSessionDTO:
    return ContestVirtualSessionDTO(
        id=session.id,
        contest_id=session.contest_id,
        user_id=session.user_id,
        started_at=session.started_at,
        ends_at=session.ends_at,
        created_at=session.created_at,
    )


def _to_clarification_dto(item: ContestClarification) -> ContestClarificationDTO:
    return ContestClarificationDTO(
        id=item.id,
        contest_id=item.contest_id,
        problem_id=item.problem_id,
        author_user_id=item.author_user_id,
        question=item.question,
        answer=item.answer,
        is_broadcast=item.is_broadcast,
        answered_by_user_id=item.answered_by_user_id,
        answered_at=item.answered_at,
        created_at=item.created_at,
    )


class ContestVirtualSessionRepository:
    def get_for_user(self, contest_id: int, user_id: int) -> ContestVirtualSessionDTO | None:
        session = ContestVirtualSession.objects.for_contest_and_user(contest_id, user_id).first()
        return _to_virtual_session_dto(session) if session is not None else None

    def get_or_create_session(
        self,
        *,
        contest_id: int,
        user_id: int,
        started_at: datetime,
        ends_at: datetime,
    ) -> tuple[ContestVirtualSessionDTO, bool]:
        try:
            with transaction.atomic():
                session, created = ContestVirtualSession.objects.get_or_create(
                    contest_id=contest_id,
                    user_id=user_id,
                    defaults={"started_at": started_at, "ends_at": ends_at},
                )
        except IntegrityError:
            session = ContestVirtualSession.objects.for_contest_and_user(contest_id, user_id).get()
            created = False
        return _to_virtual_session_dto(session), created

    def list_for_contest(self, contest_id: int) -> list[ContestVirtualSessionDTO]:
        qs = ContestVirtualSession.objects.for_contest(contest_id).order_by("started_at", "id")
        return [_to_virtual_session_dto(item) for item in qs]


class ContestClarificationRepository:
    def list_visible_to_user(self, contest_id: int, user_id: int) -> list[ContestClarificationDTO]:
        qs = ContestClarification.objects.visible_to_user(contest_id, user_id)
        return [_to_clarification_dto(item) for item in qs]

    def list_all_for_contest(self, contest_id: int) -> list[ContestClarificationDTO]:
        qs = ContestClarification.objects.for_contest(contest_id)
        return [_to_clarification_dto(item) for item in qs]

    def create_question(self, dto: CreateClarificationInputDTO) -> ContestClarificationDTO:
        item = ContestClarification.objects.create(
            contest_id=dto.contest_id,
            problem_id=dto.problem_id,
            author_user_id=dto.author_user_id,
            question=dto.question,
            is_broadcast=False,
        )
        return _to_clarification_dto(item)

    def create_announcement(
        self,
        *,
        contest_id: int,
        actor_user_id: int,
        message: str,
        problem_id: int | None = None,
    ) -> ContestClarificationDTO:
        now = utc_now()
        item = ContestClarification.objects.create(
            contest_id=contest_id,
            problem_id=problem_id,
            author_user_id=actor_user_id,
            question="",
            answer=message,
            is_broadcast=True,
            answered_by_user_id=actor_user_id,
            answered_at=now,
        )
        return _to_clarification_dto(item)

    def answer_clarification(
        self, dto: AnswerClarificationInputDTO
    ) -> ContestClarificationDTO | None:
        with transaction.atomic():
            item = (
                ContestClarification.objects.select_for_update()
                .filter(id=dto.clarification_id, contest_id=dto.contest_id)
                .first()
            )
            if item is None:
                return None
            item.answer = dto.answer
            item.is_broadcast = dto.is_broadcast
            item.answered_by_user_id = dto.answered_by_user_id
            item.answered_at = utc_now()
            item.save(
                update_fields=[
                    "answer",
                    "is_broadcast",
                    "answered_by_user_id",
                    "answered_at",
                ]
            )
            return _to_clarification_dto(item)


def mark_contest_unfrozen(contest_id: int, unfrozen_at: datetime) -> bool:
    updated = Contest.objects.filter(id=contest_id).update(unfrozen_at=unfrozen_at)
    return updated > 0
