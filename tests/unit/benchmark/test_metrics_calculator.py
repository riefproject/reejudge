from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import pytest
from benchmarks.fixtures.generate_tc_zip import generate_judgels_benchmark_zip
from benchmarks.metrics_calculator import (
    TelemetrySample,
    compute_overhead_growth_pct,
    compute_pch_ab_comparison,
    decompose_telemetry_sample,
    parse_docker_stats_line,
    summarize_series,
)
from benchmarks.run_burst_curve import parse_levels, run_burst_curve
from benchmarks.run_pch_ab import run_pch_ab_experiment


def test_decompose_telemetry_sample_computes_4_metrics_and_system_overhead() -> None:
    sample = TelemetrySample(
        enqueued_at_ms=10_000,
        picked_up_at_ms=10_040,
        compile_ms=200,
        execution_ms=300,
        worker_finished_at_ms=10_565,
        persisted_at_ms=10_590,
        worker_id="worker-0",
        pch_used=True,
    )

    metrics = decompose_telemetry_sample(sample)
    assert metrics.queue_wait_time_ms == 40.0
    assert metrics.compile_time_ms == 200.0
    assert metrics.execution_time_ms == 300.0
    assert metrics.callback_time_ms == 25.0
    # worker_wall = 525; non-work = 525 - 500 = 25; total overhead = 25 + 25 = 50.
    assert metrics.system_overhead_per_job_ms == 50.0
    assert metrics.total_end_to_end_ms == 590.0


def test_percentiles_pch_reduction_and_overhead_growth() -> None:
    summary = summarize_series([10.0, 20.0, 30.0, 40.0, 50.0])
    assert summary.count == 5
    assert summary.mean == 30.0
    assert summary.p50 == 30.0
    assert summary.p95 == 48.0

    pch_pass = compute_pch_ab_comparison([1000.0, 1000.0], [250.0, 250.0])
    assert pch_pass.mean_reduction_pct == 75.0
    assert pch_pass.meets_target_50pct is True

    pch_fail = compute_pch_ab_comparison([1000.0, 1000.0], [700.0, 700.0])
    assert pch_fail.mean_reduction_pct == 30.0
    assert pch_fail.meets_target_50pct is False

    assert compute_overhead_growth_pct(40.0, 48.0) == 20.0
    assert compute_overhead_growth_pct(40.0, 55.0) == 37.5


def test_parse_docker_stats_line_and_fixture_zip_generator() -> None:
    mib = parse_docker_stats_line("reejudge-worker|12.50%|26.4MiB / 8GiB")
    assert mib is not None
    assert mib.container_name == "reejudge-worker"
    assert mib.cpu_percent == 12.5
    assert mib.rss_mb == 26.4

    gib = parse_docker_stats_line("lms|45.00%|1.5GiB / 8GiB")
    assert gib is not None
    assert gib.rss_mb == 1536.0

    assert parse_docker_stats_line("malformed") is None

    raw_zip = generate_judgels_benchmark_zip(slug="bench", case_count=5)
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        names = set(zf.namelist())
    assert "bench_sample_1.in" in names
    assert "bench_5.out" in names
    assert len(names) == 12


def test_parse_levels_and_dry_run_runners_emit_valid_csv_and_json(tmp_path: Path) -> None:
    assert parse_levels("50, 100, 350") == [50, 100, 350]
    with pytest.raises(ValueError):
        parse_levels("0,-5")

    pch_out = tmp_path / "pch"
    pch_report = run_pch_ab_experiment(
        runs=6,
        compiler="g++",
        source_path=Path("benchmarks/fixtures/a_plus_b.cpp"),
        pch_dir=Path("/opt/reejudge/pch"),
        output_dir=pch_out,
        dry_run=True,
    )
    assert pch_report.meets_target_50pct is True
    assert (
        json.loads((pch_out / "pch_ab_results.json").read_text(encoding="utf-8"))["runs_per_arm"]
        == 6
    )
    assert (pch_out / "pch_ab_raw.csv").exists()
    assert (pch_out / "pch_ab_summary.md").exists()

    burst_out = tmp_path / "burst"
    burst_report = run_burst_curve(
        levels=[50, 100, 350],
        output_dir=burst_out,
        dry_run=True,
    )
    assert burst_report["mode"] == "dry_run"
    assert burst_report["meets_overhead_growth_target_25pct"] is True
    loaded_json = json.loads((burst_out / "burst_curve_summary.json").read_text(encoding="utf-8"))
    assert len(loaded_json["levels"]) == 3

    with (burst_out / "burst_curve_metrics.csv").open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [int(r["burst_size"]) for r in rows] == [50, 100, 350]
    assert (burst_out / "burst_curve_report.md").exists()
