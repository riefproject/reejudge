from __future__ import annotations

from typing import Self

from django.db import models
from django.db.models import Q


class ContestVirtualSessionQuerySet(models.QuerySet):
    def for_contest(self, contest_id: int) -> Self:
        return self.filter(contest_id=contest_id)

    def for_contest_and_user(self, contest_id: int, user_id: int) -> Self:
        return self.filter(contest_id=contest_id, user_id=user_id)


class ContestClarificationQuerySet(models.QuerySet):
    def for_contest(self, contest_id: int) -> Self:
        return self.filter(contest_id=contest_id).order_by("-created_at", "-id")

    def visible_to_user(self, contest_id: int, user_id: int) -> Self:
        return (
            self.filter(contest_id=contest_id)
            .filter(Q(is_broadcast=True) | Q(author_user_id=user_id))
            .order_by("-created_at", "-id")
        )
