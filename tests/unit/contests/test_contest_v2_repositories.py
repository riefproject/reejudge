from __future__ import annotations

from datetime import timedelta

import pytest

from reejudge.core.enums import ScoringStyle
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.contests.dtos.contest_dto import CreateContestInputDTO
from reejudge.modules.contests.dtos.contest_v2_dto import (
    AnswerClarificationInputDTO,
    CreateClarificationInputDTO,
)
from reejudge.modules.contests.repositories.contest_repository import ContestRepository
from reejudge.modules.contests.repositories.contest_v2_repository import (
    ContestClarificationRepository,
    ContestVirtualSessionRepository,
    mark_contest_unfrozen,
)


@pytest.mark.django_db
def test_contest_v2_virtual_session_and_clarification_repositories() -> None:
    now = utc_now()
    contest_repo = ContestRepository()
    contest = contest_repo.create_contest(
        CreateContestInputDTO(
            course_id="course-v1:Polban+CS201+2026",
            title="Contest v2 Repo Test",
            style=ScoringStyle.ICPC.value,
            start_time=now - timedelta(hours=3),
            end_time=now - timedelta(hours=1),
            allow_virtual=True,
        )
    )
    assert contest.allow_virtual is True
    assert contest.unfrozen_at is None

    assert mark_contest_unfrozen(contest.id, now) is True
    reloaded = contest_repo.get_by_id(contest.id)
    assert reloaded is not None and reloaded.unfrozen_at is not None

    vs_repo = ContestVirtualSessionRepository()
    s1, created1 = vs_repo.get_or_create_session(
        contest_id=contest.id,
        user_id=101,
        started_at=now,
        ends_at=now + timedelta(hours=2),
    )
    assert created1 is True
    s2, created2 = vs_repo.get_or_create_session(
        contest_id=contest.id,
        user_id=101,
        started_at=now + timedelta(minutes=5),
        ends_at=now + timedelta(hours=2, minutes=5),
    )
    assert created2 is False
    assert s2.id == s1.id

    clar_repo = ContestClarificationRepository()
    q_private = clar_repo.create_question(
        CreateClarificationInputDTO(
            contest_id=contest.id,
            author_user_id=101,
            question="Can N be 0?",
        )
    )
    q_other = clar_repo.create_question(
        CreateClarificationInputDTO(
            contest_id=contest.id,
            author_user_id=202,
            question="Private question from 202",
        )
    )
    clar_repo.answer_clarification(
        AnswerClarificationInputDTO(
            clarification_id=q_other.id,
            contest_id=contest.id,
            answered_by_user_id=1,
            answer="Read statement",
            is_broadcast=False,
        )
    )
    bc = clar_repo.create_announcement(
        contest_id=contest.id,
        actor_user_id=1,
        message="Input constraints clarified: N >= 1",
    )

    visible_to_101 = [c.id for c in clar_repo.list_visible_to_user(contest.id, 101)]
    assert q_private.id in visible_to_101
    assert bc.id in visible_to_101
    assert q_other.id not in visible_to_101
