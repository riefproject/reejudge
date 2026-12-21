from __future__ import annotations

from django.db import models

from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.contests.builders.contest_v2_builder import ContestVirtualSessionQuerySet


class ContestVirtualSession(models.Model):
    contest = models.ForeignKey(
        "reejudge.Contest",
        on_delete=models.CASCADE,
        related_name="virtual_sessions",
    )
    user_id = models.PositiveBigIntegerField(db_index=True)
    started_at = models.DateTimeField(default=utc_now)
    ends_at = models.DateTimeField()
    created_at = models.DateTimeField(default=utc_now)

    objects = ContestVirtualSessionQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_contest_virtual_session"
        constraints = [
            models.UniqueConstraint(
                fields=["contest", "user_id"],
                name="uq_oj_contest_virtual_user",
            ),
        ]
        indexes = [
            models.Index(
                fields=["contest", "user_id"],
                name="idx_oj_cvirt_contest_user",
            ),
        ]
