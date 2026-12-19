from __future__ import annotations

import logging
import os
import signal
import socket
from types import FrameType

from django.core.management.base import BaseCommand, CommandError, CommandParser

from reejudge.core.broker_client import RedisStreamsBrokerClient
from reejudge.core.constants import (
    DEFAULT_RECONCILE_INTERVAL_SECONDS,
    DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
)
from reejudge.core.interfaces.broker_interface import JobBrokerPort, ResultsStreamConsumerPort
from reejudge.modules.grading.interfaces import GradePublisherPort, InMemoryGradePublisher
from reejudge.modules.grading.processors import (
    EnqueueReconciler,
    GradeSyncReconciler,
    GradingResultProcessor,
    ResultConsumerLoop,
)
from reejudge.modules.grading.services import GradeSyncService

logger = logging.getLogger(__name__)


def _default_consumer_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def _resolve_grade_publisher() -> GradePublisherPort:
    try:
        from reejudge.edx_bridge.grade_publisher import OpenEdxGradePublisher

        return OpenEdxGradePublisher()
    except ImportError:
        logger.warning(
            "OpenEdxGradePublisher not available; falling back to InMemoryGradePublisher."
        )
        return InMemoryGradePublisher()


class Command(BaseCommand):
    help = "Consume grading results from Redis Streams and run enqueue & grade-sync reconcilers."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--once",
            action="store_true",
            default=False,
            help="Process one batch of results and run reconcilers once, then exit.",
        )
        parser.add_argument(
            "--consumer-id",
            type=str,
            default=_default_consumer_id(),
            help="Unique consumer name within the lms-consumers group.",
        )
        parser.add_argument(
            "--reconcile-interval-sec",
            type=int,
            default=DEFAULT_RECONCILE_INTERVAL_SECONDS,
            help="Interval in seconds between reconciler & XAUTOCLAIM sweeps.",
        )
        parser.add_argument(
            "--reclaim-min-idle-ms",
            type=int,
            default=DEFAULT_RESULTS_RECLAIM_MIN_IDLE_MS,
            help="Minimum idle time in ms before XAUTOCLAIM steals pending results.",
        )
        parser.add_argument(
            "--block-ms",
            type=int,
            default=2_000,
            help="Blocking read timeout in milliseconds for XREADGROUP.",
        )

    def build_consumer_loop(
        self,
        *,
        consumer_id: str,
        reconcile_interval_sec: int,
        reclaim_min_idle_ms: int,
        block_ms: int,
        broker: JobBrokerPort | None = None,
        stream_consumer: ResultsStreamConsumerPort | None = None,
        grade_publisher: GradePublisherPort | None = None,
    ) -> ResultConsumerLoop:
        default_client: RedisStreamsBrokerClient | None = None
        if broker is None or stream_consumer is None:
            default_client = RedisStreamsBrokerClient()
        resolved_broker: JobBrokerPort = broker or default_client  # type: ignore[assignment]
        resolved_stream: ResultsStreamConsumerPort = (
            stream_consumer or default_client  # type: ignore[assignment]
        )
        resolved_publisher = grade_publisher or _resolve_grade_publisher()
        grade_sync_service = GradeSyncService(grade_publisher=resolved_publisher)
        result_processor = GradingResultProcessor(
            broker=resolved_broker,
            grade_publisher=resolved_publisher,
            grade_sync_service=grade_sync_service,
        )
        enqueue_reconciler = EnqueueReconciler(broker=resolved_broker)
        grade_sync_reconciler = GradeSyncReconciler(grade_sync_service=grade_sync_service)
        return ResultConsumerLoop(
            stream_consumer=resolved_stream,
            result_processor=result_processor,
            enqueue_reconciler=enqueue_reconciler,
            grade_sync_reconciler=grade_sync_reconciler,
            consumer_id=consumer_id,
            block_ms=block_ms,
            reclaim_min_idle_ms=reclaim_min_idle_ms,
            reconcile_interval_sec=reconcile_interval_sec,
        )

    def handle(self, *args: object, **options: object) -> None:
        reconcile_interval = int(str(options["reconcile_interval_sec"]))
        reclaim_min_idle = int(str(options["reclaim_min_idle_ms"]))
        block_ms = int(str(options["block_ms"]))
        if reconcile_interval < 1:
            raise CommandError("--reconcile-interval-sec must be at least 1.")
        if reclaim_min_idle < 0:
            raise CommandError("--reclaim-min-idle-ms must be non-negative.")

        loop = self.build_consumer_loop(
            consumer_id=str(options["consumer_id"]),
            reconcile_interval_sec=reconcile_interval,
            reclaim_min_idle_ms=reclaim_min_idle,
            block_ms=block_ms,
        )

        if bool(options["once"]):
            processed = loop.run_once()
            self.stdout.write(f"Processed {processed} result message(s) in --once mode.")
            return

        def _handle_signal(signum: int, _frame: FrameType | None) -> None:
            logger.info("Received signal %d; stopping reejudge_consume_results cleanly.", signum)
            loop.request_stop()

        signal.signal(signal.SIGTERM, _handle_signal)
        signal.signal(signal.SIGINT, _handle_signal)
        processed = loop.run_forever()
        self.stdout.write(f"Stopped reejudge_consume_results after {processed} message(s).")
