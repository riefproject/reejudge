from __future__ import annotations

import logging

from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.modules.grading.interfaces.grade_publisher_interface import ContestLookupPort

logger = logging.getLogger(__name__)


class ResultRedisCleaner:
    """Best-effort post-Phase-1 Redis state cleanup outside DB transactions."""

    def __init__(
        self,
        *,
        broker: JobBrokerPort,
        contest_lookup: ContestLookupPort | None = None,
    ) -> None:
        self._broker = broker
        self._contest_lookup = contest_lookup

    def cleanup_after_result(
        self,
        *,
        job_id: str,
        user_id: int | None,
        problem_id: int | None,
    ) -> None:
        if user_id is not None:
            try:
                self._broker.release_pending_slot(user_id=user_id, job_id=job_id)
            except Exception:
                logger.warning(
                    "Failed releasing pending slot job_id=%s user_id=%s", job_id, user_id
                )

        try:
            self._broker.clear_running_status(job_id)
        except Exception:
            logger.warning("Failed clearing status cache job_id=%s", job_id)

        if problem_id is not None and self._contest_lookup is not None:
            for contest_id in self._contest_lookup.list_contest_ids_for_problem(problem_id):
                try:
                    self._broker.invalidate_scoreboard(contest_id)
                except Exception:
                    logger.warning("Failed invalidating scoreboard contest_id=%s", contest_id)
