from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from benchmarks.metrics_calculator import (  # noqa: E402
    BurstLevelSummary,
    ContainerResourceSample,
    TelemetrySample,
    compute_overhead_growth_pct,
    parse_docker_stats_line,
    summarize_burst_level,
)

DEFAULT_LEVELS = "50,100,200,350,500"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "results"
DEFAULT_CONTAINERS = ("lms", "reejudge-consumer", "reejudge-redis", "reejudge-worker")


def parse_levels(raw: str) -> list[int]:
    levels = [int(part.strip()) for part in raw.split(",") if part.strip()]
    if not levels or any(lvl < 1 for lvl in levels):
        raise ValueError("--levels must contain positive integers separated by commas.")
    return levels


def sample_docker_stats(
    container_names: tuple[str, ...] = DEFAULT_CONTAINERS,
) -> list[ContainerResourceSample]:
    cmd = [
        "docker",
        "stats",
        "--no-stream",
        "--format",
        "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}",
        *container_names,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []

    samples: list[ContainerResourceSample] = []
    for line in proc.stdout.splitlines():
        parsed = parse_docker_stats_line(line)
        if parsed is not None:
            samples.append(parsed)
    return samples


def _generate_dry_run_level(burst_size: int) -> BurstLevelSummary:
    base_ts = 1_766_078_400_000
    samples: list[TelemetrySample] = []
    for idx in range(burst_size):
        enqueued = base_ts + idx * 2
        queue_wait = 15 + idx * 12
        picked_up = enqueued + queue_wait
        compile_ms = 215 + (idx % 5) * 6
        exec_ms = 85 + (idx % 4) * 5
        sandbox_overhead = 18 + (idx % 3) * 2
        finished = picked_up + compile_ms + exec_ms + sandbox_overhead
        callback_ms = 22 + (idx % 4) * 2 + (2 if burst_size >= 350 else 0)
        persisted = finished + callback_ms
        samples.append(
            TelemetrySample(
                enqueued_at_ms=enqueued,
                picked_up_at_ms=picked_up,
                compile_ms=compile_ms,
                execution_ms=exec_ms,
                worker_finished_at_ms=finished,
                persisted_at_ms=persisted,
                worker_id="worker-dry-run-0",
                pch_used=True,
            )
        )

    ts = datetime.now(UTC).isoformat()
    resources = [
        ContainerResourceSample("lms", round(12.0 + burst_size * 0.03, 2), 420.0, ts),
        ContainerResourceSample("reejudge-consumer", round(4.0 + burst_size * 0.01, 2), 145.0, ts),
        ContainerResourceSample("reejudge-redis", round(1.5 + burst_size * 0.004, 2), 28.5, ts),
        ContainerResourceSample("reejudge-worker", 96.0, 26.4, ts),
    ]
    return summarize_burst_level(burst_size, samples, resources)


def _fire_live_burst_requests(
    *,
    base_url: str,
    problem_id: int,
    token: str,
    source_code: str,
    burst_size: int,
) -> list[int]:
    url = f"{base_url.rstrip('/')}/api/reejudge/v1/problems/{problem_id}/submissions/"
    body = json.dumps({"language": "CPP20", "source_code": source_code}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }

    def _submit_one(_idx: int) -> int:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return int(resp.status)

    with ThreadPoolExecutor(max_workers=min(burst_size, 64)) as pool:
        return list(pool.map(_submit_one, range(burst_size)))


def run_burst_curve(
    *,
    levels: list[int],
    output_dir: Path,
    dry_run: bool,
    base_url: str | None = None,
    problem_id: int | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    summaries: list[BurstLevelSummary] = []
    if dry_run:
        for lvl in levels:
            summaries.append(_generate_dry_run_level(lvl))
    else:
        if not base_url or not problem_id or not token:
            raise ValueError("Live mode requires --base-url, --problem-id, and --token.")
        fixture_src = (Path(__file__).resolve().parent / "fixtures" / "a_plus_b.cpp").read_text(
            encoding="utf-8"
        )
        for lvl in levels:
            _fire_live_burst_requests(
                base_url=base_url,
                problem_id=problem_id,
                token=token,
                source_code=fixture_src,
                burst_size=lvl,
            )
            resources = sample_docker_stats()
            summaries.append(summarize_burst_level(lvl, [], resources))

    overhead_by_level = {s.burst_size: s.system_overhead_per_job_ms.mean for s in summaries}
    growth_50_to_350: float | None = None
    if 50 in overhead_by_level and 350 in overhead_by_level:
        growth_50_to_350 = compute_overhead_growth_pct(
            overhead_by_level[50],
            overhead_by_level[350],
        )

    report: dict[str, Any] = {
        "mode": "dry_run" if dry_run else "live",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "levels": [s.to_dict() for s in summaries],
        "system_overhead_growth_50_to_350_pct": growth_50_to_350,
        "meets_overhead_growth_target_25pct": (
            growth_50_to_350 <= 25.0 if growth_50_to_350 is not None else None
        ),
    }
    _write_burst_outputs(output_dir, summaries, report)
    return report


def _write_burst_outputs(
    output_dir: Path,
    summaries: list[BurstLevelSummary],
    report: dict[str, Any],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "burst_curve_summary.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    with (output_dir / "burst_curve_metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "burst_size",
                "job_count",
                "queue_wait_p50_ms",
                "queue_wait_p95_ms",
                "compile_p50_ms",
                "compile_p95_ms",
                "execution_p50_ms",
                "execution_p95_ms",
                "callback_p50_ms",
                "callback_p95_ms",
                "system_overhead_mean_ms",
                "system_overhead_p95_ms",
            ]
        )
        for s in summaries:
            writer.writerow(
                [
                    s.burst_size,
                    s.job_count,
                    s.queue_wait_ms.p50,
                    s.queue_wait_ms.p95,
                    s.compile_time_ms.p50,
                    s.compile_time_ms.p95,
                    s.execution_time_ms.p50,
                    s.execution_time_ms.p95,
                    s.callback_time_ms.p50,
                    s.callback_time_ms.p95,
                    s.system_overhead_per_job_ms.mean,
                    s.system_overhead_per_job_ms.p95,
                ]
            )

    md_lines = [
        "# Burst Scalability Curve (4-Metric Telemetry Summary)",
        "",
        "| Burst | Queue Wait P50/P95 (ms) | Compile P50/P95 (ms) | Execution P50/P95 (ms) "
        "| Callback P50/P95 (ms) | System Overhead Mean (ms) |",
        "| :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in summaries:
        md_lines.append(
            f"| {s.burst_size} | {s.queue_wait_ms.p50:.1f} / {s.queue_wait_ms.p95:.1f} "
            f"| {s.compile_time_ms.p50:.1f} / {s.compile_time_ms.p95:.1f} "
            f"| {s.execution_time_ms.p50:.1f} / {s.execution_time_ms.p95:.1f} "
            f"| {s.callback_time_ms.p50:.1f} / {s.callback_time_ms.p95:.1f} "
            f"| {s.system_overhead_per_job_ms.mean:.2f} |"
        )
    growth = report["system_overhead_growth_50_to_350_pct"]
    if growth is not None:
        md_lines.extend(
            [
                "",
                f"- **System Overhead Growth (50 -> 350)**: `{growth:.2f}%` "
                f"(target `<= 25%`: `{report['meets_overhead_growth_target_25pct']}`)",
            ]
        )
    (output_dir / "burst_curve_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 4-metric burst scalability benchmark.")
    parser.add_argument("--levels", type=str, default=DEFAULT_LEVELS)
    parser.add_argument("--base-url", type=str, default=None)
    parser.add_argument("--problem-id", type=int, default=None)
    parser.add_argument("--token", type=str, default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--dry-run", action="store_true", default=False)
    args = parser.parse_args()

    report = run_burst_curve(
        levels=parse_levels(args.levels),
        output_dir=args.output_dir,
        dry_run=args.dry_run,
        base_url=args.base_url,
        problem_id=args.problem_id,
        token=args.token,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
