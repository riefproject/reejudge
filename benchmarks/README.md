# `reejudge` Empirical Benchmark Suite

Reproducible benchmark suite for evaluating **`reejudge`** across two controlled experiments without comparing raw millisecond latency against legacy hardware:

1. **Experiment A — A/B C++20 Precompiled Header (`bits/stdc++.h.gch`)**:
   - Measures `compile_ms` across `N` compilations (`--runs 30`) with PCH enabled (`-I/opt/reejudge/pch -H`) versus disabled.
   - Reports Mean, P50, P95, and percentage reduction (target `>= 50%`).
2. **Experiment B — Burst Scalability Curve (`50`, `100`, `200`, `350`, `500` concurrent submissions)**:
   - Decomposes every grading job into 4 metrics from `oj_grading_telemetry`:
     - `queue_wait_time = picked_up_at_ms - enqueued_at_ms`
     - `compile_time = compile_ms`
     - `execution_time = execution_ms`
     - `callback_time = persisted_at_ms - worker_finished_at_ms`
   - Computes `system_overhead_per_job = ((worker_finished_at_ms - picked_up_at_ms) - (compile_ms + execution_ms)) + callback_time` and verifies growth from `50 -> 350` stays `<= 25%`.
   - Captures container CPU% and RSS MB separately for `lms`, `reejudge-consumer`, `reejudge-redis`, and `reejudge-worker` via `docker stats`.

## Usage

### Dry-Run (Offline Schema & Pipeline Check)
```bash
uv run python -m benchmarks.run_pch_ab --runs 10 --dry-run
uv run python -m benchmarks.run_burst_curve --levels 50,100,200,350,500 --dry-run
```

### Live Runs (Linux Worker VM / Staging Cluster)
```bash
uv run python -m benchmarks.run_pch_ab --runs 30 --pch-dir /opt/reejudge/pch
uv run python -m benchmarks.run_burst_curve \
  --levels 50,100,200,350,500 \
  --base-url https://oedx.aksavata.org \
  --problem-id 1 \
  --token "$REEJUDGE_BENCH_TOKEN"
```

Outputs are written to `benchmarks/results/` (gitignored):
- `pch_ab_results.json`, `pch_ab_raw.csv`, `pch_ab_summary.md`
- `burst_curve_summary.json`, `burst_curve_metrics.csv`, `burst_curve_report.md`
