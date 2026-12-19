from __future__ import annotations

from datetime import datetime

from django.db import transaction

from reejudge.core.enums import GradingStatus, Verdict
from reejudge.modules.submissions.dtos.submission_dto import (
    CustomRunOutputDTO,
    CustomRunStatusDTO,
    PendingCustomRunRecordDTO,
)
from reejudge.modules.submissions.models.custom_run_model import CustomRun


def _to_status_dto(run: CustomRun) -> CustomRunStatusDTO:
    return CustomRunStatusDTO(
        custom_run_id=run.id,
        job_id=run.job_id,
        problem_id=run.problem_id,
        user_id=run.user_id,
        language=run.language,
        status=run.status,
        verdict=run.verdict,
        time_ms=run.time_ms,
        memory_kb=run.memory_kb,
        compile_output=run.compile_output,
        stdout_text=run.stdout_text,
        stderr_text=run.stderr_text,
        created_at=run.created_at,
    )


_TERMINAL_CUSTOM_RUN_STATUSES = frozenset(
    {
        GradingStatus.GRADED.value,
        GradingStatus.SYSTEM_ERROR.value,
        GradingStatus.DEAD_LETTER.value,
    }
)


class CustomRunRepository:
    def create_custom_run(
        self,
        *,
        job_id: str,
        problem_id: int,
        user_id: int,
        language: str,
        source_code: str,
        custom_input: str,
    ) -> CustomRunOutputDTO:
        run = CustomRun.objects.create(
            job_id=job_id,
            problem_id=problem_id,
            user_id=user_id,
            language=language,
            source_code=source_code,
            custom_input=custom_input,
            status=GradingStatus.PENDING_ENQUEUE.value,
        )
        return CustomRunOutputDTO(
            custom_run_id=run.id,
            job_id=run.job_id,
            status=run.status,
            created_at=run.created_at,
        )

    def mark_queued_if_pending(self, custom_run_id: int, broker_msg_id: str) -> int:
        return int(
            CustomRun.objects.filter(
                id=custom_run_id,
                status=GradingStatus.PENDING_ENQUEUE.value,
            ).update(
                status=GradingStatus.QUEUED.value,
                broker_msg_id=broker_msg_id,
            )
        )

    def get_by_id(self, custom_run_id: int) -> CustomRunStatusDTO | None:
        run = CustomRun.objects.filter(id=custom_run_id).first()
        return _to_status_dto(run) if run is not None else None

    def persist_result(
        self,
        *,
        custom_run_id: int,
        status: str,
        verdict: str | None,
        time_ms: int | None,
        memory_kb: int | None,
        compile_output: str | None,
        stdout_text: str | None,
        stderr_text: str | None,
    ) -> CustomRunStatusDTO | None:
        with transaction.atomic():
            run = CustomRun.objects.select_for_update().filter(id=custom_run_id).first()
            if run is None:
                return None
            if run.status in _TERMINAL_CUSTOM_RUN_STATUSES:
                return _to_status_dto(run)
            run.status = status
            run.verdict = verdict
            run.time_ms = time_ms
            run.memory_kb = memory_kb
            run.compile_output = compile_output
            run.stdout_text = stdout_text
            run.stderr_text = stderr_text
            run.save(
                update_fields=[
                    "status",
                    "verdict",
                    "time_ms",
                    "memory_kb",
                    "compile_output",
                    "stdout_text",
                    "stderr_text",
                ]
            )
            return _to_status_dto(run)

    def delete_older_than(self, cutoff_dt: datetime) -> int:
        deleted_count, _ = CustomRun.objects.older_than(cutoff_dt).delete()
        return int(deleted_count)

    def find_stale_pending_enqueue(
        self,
        cutoff_dt: datetime,
        *,
        limit: int = 100,
    ) -> list[PendingCustomRunRecordDTO]:
        qs = CustomRun.objects.pending_enqueue_stale(cutoff_dt).order_by("created_at", "id")[:limit]
        return [
            PendingCustomRunRecordDTO(
                custom_run_id=run.id,
                job_id=run.job_id,
                problem_id=run.problem_id,
                user_id=run.user_id,
                language=run.language,
                source_code=run.source_code,
                custom_input=run.custom_input,
                created_at=run.created_at,
            )
            for run in qs
        ]

    def mark_system_error_if_pending(self, custom_run_id: int) -> int:
        return int(
            CustomRun.objects.filter(
                id=custom_run_id,
                status=GradingStatus.PENDING_ENQUEUE.value,
            ).update(
                status=GradingStatus.SYSTEM_ERROR.value,
                verdict=Verdict.SE.value,
            )
        )
