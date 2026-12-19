from __future__ import annotations

from reejudge.modules.grading.dtos.grading_result_dto import (
    GradingTelemetryRecordDTO,
    TelemetryPayloadDTO,
)
from reejudge.modules.grading.models.grading_telemetry_model import GradingTelemetry


def _to_telemetry_dto(row: GradingTelemetry) -> GradingTelemetryRecordDTO:
    return GradingTelemetryRecordDTO(
        grading_run_id=row.grading_run_id,
        enqueued_at_ms=row.enqueued_at_ms,
        picked_up_at_ms=row.picked_up_at_ms,
        compile_ms=row.compile_ms,
        execution_ms=row.execution_ms,
        worker_finished_at_ms=row.worker_finished_at_ms,
        persisted_at_ms=row.persisted_at_ms,
        worker_id=row.worker_id,
        pch_used=row.pch_used,
    )


class GradingTelemetryRepository:
    def upsert_for_run(
        self,
        *,
        grading_run_id: int,
        telemetry: TelemetryPayloadDTO,
        persisted_at_ms: int,
    ) -> GradingTelemetryRecordDTO:
        row, _ = GradingTelemetry.objects.update_or_create(
            grading_run_id=grading_run_id,
            defaults={
                "enqueued_at_ms": telemetry.enqueued_at_ms,
                "picked_up_at_ms": telemetry.picked_up_at_ms,
                "compile_ms": telemetry.compile_ms,
                "execution_ms": telemetry.execution_ms,
                "worker_finished_at_ms": telemetry.worker_finished_at_ms,
                "persisted_at_ms": persisted_at_ms,
                "worker_id": telemetry.worker_id,
                "pch_used": telemetry.pch_used,
            },
        )
        return _to_telemetry_dto(row)

    def get_by_run_id(self, grading_run_id: int) -> GradingTelemetryRecordDTO | None:
        row = GradingTelemetry.objects.filter(grading_run_id=grading_run_id).first()
        return _to_telemetry_dto(row) if row is not None else None
