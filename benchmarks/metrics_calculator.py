from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

_MEM_UNIT_TO_MB: dict[str, float] = {
    "B": 1.0 / (1024.0 * 1024.0),
    "KIB": 1.0 / 1024.0,
    "KB": 1.0 / 1000.0,
    "MIB": 1.0,
    "MB": 1000.0 * 1000.0 / (1024.0 * 1024.0),
    "GIB": 1024.0,
    "GB": 1000.0 * 1000.0 * 1000.0 / (1024.0 * 1024.0),
}
_MEM_TOKEN_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)")


@dataclass(frozen=True, slots=True)
class TelemetrySample:
    enqueued_at_ms: int
    picked_up_at_ms: int
    compile_ms: int
    execution_ms: int
    worker_finished_at_ms: int
    persisted_at_ms: int
    worker_id: str
    pch_used: bool


@dataclass(frozen=True, slots=True)
class DecomposedJobMetrics:
    queue_wait_time_ms: float
    compile_time_ms: float
    execution_time_ms: float
    callback_time_ms: float
    system_overhead_per_job_ms: float
    total_end_to_end_ms: float


@dataclass(frozen=True, slots=True)
class PercentileSummary:
    count: int
    mean: float
    p50: float
    p95: float
    min_val: float
    max_val: float

    def to_dict(self) -> dict[str, float | int]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PchComparisonReport:
    runs_per_arm: int
    without_pch: PercentileSummary
    with_pch: PercentileSummary
    mean_reduction_pct: float
    p50_reduction_pct: float
    meets_target_50pct: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "runs_per_arm": self.runs_per_arm,
            "without_pch": self.without_pch.to_dict(),
            "with_pch": self.with_pch.to_dict(),
            "mean_reduction_pct": self.mean_reduction_pct,
            "p50_reduction_pct": self.p50_reduction_pct,
            "meets_target_50pct": self.meets_target_50pct,
        }


@dataclass(frozen=True, slots=True)
class ContainerResourceSample:
    container_name: str
    cpu_percent: float
    rss_mb: float
    timestamp_utc: str


@dataclass(frozen=True, slots=True)
class BurstLevelSummary:
    burst_size: int
    job_count: int
    queue_wait_ms: PercentileSummary
    compile_time_ms: PercentileSummary
    execution_time_ms: PercentileSummary
    callback_time_ms: PercentileSummary
    system_overhead_per_job_ms: PercentileSummary
    end_to_end_ms: PercentileSummary
    resource_profiles: tuple[ContainerResourceSample, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "burst_size": self.burst_size,
            "job_count": self.job_count,
            "queue_wait_ms": self.queue_wait_ms.to_dict(),
            "compile_time_ms": self.compile_time_ms.to_dict(),
            "execution_time_ms": self.execution_time_ms.to_dict(),
            "callback_time_ms": self.callback_time_ms.to_dict(),
            "system_overhead_per_job_ms": self.system_overhead_per_job_ms.to_dict(),
            "end_to_end_ms": self.end_to_end_ms.to_dict(),
            "resource_profiles": [asdict(item) for item in self.resource_profiles],
        }


def decompose_telemetry_sample(sample: TelemetrySample) -> DecomposedJobMetrics:
    queue_wait = max(0.0, float(sample.picked_up_at_ms - sample.enqueued_at_ms))
    compile_ms = max(0.0, float(sample.compile_ms))
    exec_ms = max(0.0, float(sample.execution_ms))
    callback_ms = max(0.0, float(sample.persisted_at_ms - sample.worker_finished_at_ms))
    worker_wall = max(0.0, float(sample.worker_finished_at_ms - sample.picked_up_at_ms))
    worker_non_work_overhead = max(0.0, worker_wall - (compile_ms + exec_ms))
    system_overhead = worker_non_work_overhead + callback_ms
    total_e2e = max(0.0, float(sample.persisted_at_ms - sample.enqueued_at_ms))

    return DecomposedJobMetrics(
        queue_wait_time_ms=round(queue_wait, 3),
        compile_time_ms=round(compile_ms, 3),
        execution_time_ms=round(exec_ms, 3),
        callback_time_ms=round(callback_ms, 3),
        system_overhead_per_job_ms=round(system_overhead, 3),
        total_end_to_end_ms=round(total_e2e, 3),
    )


def compute_percentile(sorted_values: list[float], percentile: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(sorted_values[0], 3)
    clamped = max(0.0, min(100.0, percentile))
    rank = (clamped / 100.0) * (len(sorted_values) - 1)
    low_idx = math.floor(rank)
    high_idx = math.ceil(rank)
    if low_idx == high_idx:
        return round(sorted_values[low_idx], 3)
    weight = rank - low_idx
    interpolated = sorted_values[low_idx] * (1.0 - weight) + sorted_values[high_idx] * weight
    return round(interpolated, 3)


def summarize_series(values: list[float]) -> PercentileSummary:
    if not values:
        return PercentileSummary(count=0, mean=0.0, p50=0.0, p95=0.0, min_val=0.0, max_val=0.0)
    ordered = sorted(float(v) for v in values)
    mean = sum(ordered) / len(ordered)
    return PercentileSummary(
        count=len(ordered),
        mean=round(mean, 3),
        p50=compute_percentile(ordered, 50.0),
        p95=compute_percentile(ordered, 95.0),
        min_val=round(ordered[0], 3),
        max_val=round(ordered[-1], 3),
    )


def compute_pch_ab_comparison(
    without_pch_ms: list[float],
    with_pch_ms: list[float],
    *,
    target_reduction_pct: float = 50.0,
) -> PchComparisonReport:
    without_summary = summarize_series(without_pch_ms)
    with_summary = summarize_series(with_pch_ms)
    mean_red = _reduction_pct(without_summary.mean, with_summary.mean)
    p50_red = _reduction_pct(without_summary.p50, with_summary.p50)
    return PchComparisonReport(
        runs_per_arm=min(len(without_pch_ms), len(with_pch_ms)),
        without_pch=without_summary,
        with_pch=with_summary,
        mean_reduction_pct=mean_red,
        p50_reduction_pct=p50_red,
        meets_target_50pct=mean_red >= target_reduction_pct,
    )


def compute_overhead_growth_pct(baseline_overhead_ms: float, target_overhead_ms: float) -> float:
    if baseline_overhead_ms <= 0.0:
        return 0.0
    return round(((target_overhead_ms - baseline_overhead_ms) / baseline_overhead_ms) * 100.0, 2)


def summarize_burst_level(
    burst_size: int,
    samples: list[TelemetrySample],
    resource_profiles: list[ContainerResourceSample],
) -> BurstLevelSummary:
    decomposed = [decompose_telemetry_sample(s) for s in samples]
    return BurstLevelSummary(
        burst_size=burst_size,
        job_count=len(decomposed),
        queue_wait_ms=summarize_series([m.queue_wait_time_ms for m in decomposed]),
        compile_time_ms=summarize_series([m.compile_time_ms for m in decomposed]),
        execution_time_ms=summarize_series([m.execution_time_ms for m in decomposed]),
        callback_time_ms=summarize_series([m.callback_time_ms for m in decomposed]),
        system_overhead_per_job_ms=summarize_series(
            [m.system_overhead_per_job_ms for m in decomposed]
        ),
        end_to_end_ms=summarize_series([m.total_end_to_end_ms for m in decomposed]),
        resource_profiles=tuple(resource_profiles),
    )


def parse_docker_stats_line(raw_line: str) -> ContainerResourceSample | None:
    parts = [part.strip() for part in raw_line.split("|")]
    if len(parts) < 3 or not parts[0]:
        return None
    name = parts[0]
    cpu_raw = parts[1].rstrip("%").strip()
    mem_used_part = parts[2].split("/")[0].strip()

    try:
        cpu_pct = float(cpu_raw)
    except ValueError:
        return None

    match = _MEM_TOKEN_RE.match(mem_used_part)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2).upper()
    factor = _MEM_UNIT_TO_MB.get(unit)
    if factor is None:
        return None

    return ContainerResourceSample(
        container_name=name,
        cpu_percent=round(cpu_pct, 2),
        rss_mb=round(amount * factor, 2),
        timestamp_utc=datetime.now(UTC).isoformat(),
    )


def _reduction_pct(baseline: float, improved: float) -> float:
    if baseline <= 0.0:
        return 0.0
    return round(((baseline - improved) / baseline) * 100.0, 2)
