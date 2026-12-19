from __future__ import annotations

import logging
import time
from typing import Any

from reejudge.core.constants import (
    DEFAULT_RECONCILE_INTERVAL_SECONDS,
    DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
)
from reejudge.core.interfaces.broker_interface import ResultsStreamConsumerPort
from reejudge.modules.grading.dtos.grading_result_dto import GradingResultMessageDTO
from reejudge.modules.grading.processors.enqueue_reconciler import EnqueueReconciler
from reejudge.modules.grading.processors.grade_sync_reconciler import GradeSyncReconciler
from reejudge.modules.grading.processors.grading_result_processor import GradingResultProcessor

logger = logging.getLogger(__name__)


class ResultConsumerLoop:
    def __init__(
        self,
        *,
        stream_consumer: ResultsStreamConsumerPort,
        result_processor: GradingResultProcessor,
        enqueue_reconciler: EnqueueReconciler,
        grade_sync_reconciler: GradeSyncReconciler,
        consumer_id: str,
        batch_size: int = 10,
        block_ms: int = 2_000,
        reclaim_min_idle_ms: int = DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
        reconcile_interval_sec: int = DEFAULT_RECONCILE_INTERVAL_SECONDS,
    ) -> None:
        self._stream_consumer = stream_consumer
        self._result_processor = result_processor
        self._enqueue_reconciler = enqueue_reconciler
        self._grade_sync_reconciler = grade_sync_reconciler
        self._consumer_id = consumer_id
        self._batch_size = batch_size
        self._block_ms = block_ms
        self._reclaim_min_idle_ms = reclaim_min_idle_ms
        self._reconcile_interval_sec = reconcile_interval_sec
        self._should_stop = False

    def request_stop(self) -> None:
        self._should_stop = True

    def run_once(self) -> int:
        self._stream_consumer.ensure_results_group()
        processed = self._drain_reclaimed_results()
        processed += self._drain_new_results(block_ms=min(self._block_ms, 200))
        self._run_reconcilers()
        return processed

    def run_forever(self) -> int:
        self._stream_consumer.ensure_results_group()
        total_processed = 0
        last_reconcile_at = 0.0

        while not self._should_stop:
            now_mono = time.monotonic()
            if now_mono - last_reconcile_at >= self._reconcile_interval_sec:
                total_processed += self._drain_reclaimed_results()
                self._run_reconcilers()
                last_reconcile_at = now_mono

            total_processed += self._drain_new_results(block_ms=self._block_ms)

        return total_processed

    def _drain_reclaimed_results(self) -> int:
        entries = self._stream_consumer.autoclaim_stale_results(
            self._consumer_id,
            min_idle_ms=self._reclaim_min_idle_ms,
            count=self._batch_size,
        )
        return self._process_entries(entries)

    def _drain_new_results(self, *, block_ms: int) -> int:
        entries = self._stream_consumer.read_results_batch(
            self._consumer_id,
            count=self._batch_size,
            block_ms=block_ms,
        )
        return self._process_entries(entries)

    def _process_entries(self, entries: list[tuple[str, dict[str, Any]]]) -> int:
        processed = 0
        for msg_id, payload in entries:
            try:
                dto = GradingResultMessageDTO.from_dict(payload)
            except (KeyError, TypeError, ValueError):
                logger.exception("Malformed result payload msg_id=%s; acknowledging.", msg_id)
                self._stream_consumer.ack_result(msg_id)
                continue

            outcome = self._result_processor.process_message(dto)
            processed += 1
            if outcome.should_ack:
                self._stream_consumer.ack_result(msg_id)
        return processed

    def _run_reconcilers(self) -> None:
        self._enqueue_reconciler.run_once()
        self._grade_sync_reconciler.run_once()
