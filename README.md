# `reejudge`

External Online Judge plugin and isolated grading subsystem for **Open edX (`release/ulmo.2`)**.

## Architecture Overview

`reejudge` separates LMS request handling from untrusted code execution across three decoupled components:

1. **Host Core (`src/reejudge/` — Python `>= 3.11`, Django + DRF + `XBlock >= 5.2.0`)**:
   - Modular monolith with strict one-way layer boundaries (`controllers / edx_bridge / processors / management` → `services` → `repositories` → `builders` → `models` → `core`).
   - 10 dedicated MySQL 8 `oj_*` tables (`InnoDB`, `utf8mb4`), never writing directly to Open edX core tables.
   - Per-language `starter_code` (`C`, `CPP20`, `PY312`), `GET /api/reejudge/v1/problems/{problem_id}/editor-state/` (defaulting to the user's last submission with starter-code fallback), and `DELETE /api/reejudge/v1/custom-runs/{custom_run_id}/`.
   - `ReejudgeXBlock` (`ScorableXBlockMixin`, `CompletableXBlockMixin`, `StudioEditableXBlockMixin`, `SafeScoreField`, `web_fragments.fragment.Fragment`, `public_view`), Course Tabs (`OnlineJudgeAdminTab`, `OnlineJudgeTab`), and Hybrid Frontend Bridge (`/oj-assets/` & `/oj/` via Tutor Caddy).
   - `reejudge-consumer` (`manage.py reejudge_consume_results`): Two-Phase Grade Sync (`SCORE_PUBLISHED(only_if_higher=False)` + `BlockCompletion`), single-writer 4-metric telemetry, Enqueue & Grade-Sync reconcilers, and symmetric `XAUTOCLAIM` recovery on `oj:results`.
2. **Communicator (`docker/redis/` — Isolated Redis 7)**:
   - Dedicated Redis 7 instance (`AOF`, `noeviction`, least-privilege ACL users `oj_host` and `oj_worker`), isolated from Tutor's host Redis.
   - Priority streams (`oj:jobs:high`, `oj:jobs:normal`, `oj:jobs:low`), reply stream (`oj:results`), dead-letter queue (`oj:jobs:dlq`), atomic Lua ZSET pending-slot guard (`oj:pending:user:{user_id}`), status cache (`oj:status_cache:{job_id}`), and scoreboard cache (`oj:scoreboard:{contest_id}:{OFFICIAL|FROZEN}`).
3. **Isolated Grader Worker (`worker/` — Rust + Tokio + Linux `isolate >= v2.0`)**:
   - Executes untrusted `C`, `C++20`, `Python 3.12`, `Java 21`, `Node.js 22`, `Go 1.24`, and `Rust` code inside Linux `isolate` (`cgroups v2`, `--cg`, `--cg-mem`, stack limit `-k`, extra-time grace `-x0.5`, outbound network disabled).
   - Precompiled `C++20` header (`bits/stdc++.h.gch`) verified with `-H`, Single-Flight HMAC-authenticated bundle cache with LRU quota, native streaming diff & float-epsilon checkers, isolated Custom Checker (`C++20`/`Python 3.12`), and `FakeSandbox` for native macOS development tests.

---

## Local Development & Verification

### Host Core (Python / `uv`)

```bash
uv sync --all-extras --dev
uv run pytest tests/ -k "not redis"
uv run ruff check src tests benchmarks tutor_plugin
uv run ruff format --check src tests benchmarks tutor_plugin
uv run python tests/manage.py makemigrations --check --dry-run
uv run python tests/manage.py spectacular --validate --fail-on-warn
```

### Interactive Swagger / OpenAPI 3 Docs

Start the standalone Django dev server (`tests/test_project/`):

```bash
uv run python tests/manage.py migrate
uv run python tests/manage.py runserver
```

- OpenAPI 3 Schema: `http://127.0.0.1:8000/api/reejudge/v1/schema/`
- Swagger UI: `http://127.0.0.1:8000/api/reejudge/v1/docs/`

### Isolated Redis 7 (Optional Live Integration Tests)

```bash
cp docker/redis/users.acl.example docker/redis/users.acl
docker compose -f docker/redis/docker-compose.redis.yml up -d
uv run pytest -v tests/integration/test_redis_lua_acl.py tests/integration/test_consumer_xautoclaim.py
```

### Rust Grader Worker

```bash
cd worker
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
```

Linux `isolate >= v2.0` + C++20 PCH container verification (Docker Linux VM on macOS or Linux host):

```bash
docker compose -f worker/worker-compose.dev.yml run --rm worker cargo test -- --ignored
```

---

## Problem Authoring Guide (Judgels ZIP & Custom Checker)

### Supported ZIP Test Case Naming (`TestGroup 0`, `-1`, `1..K`)

Upload a `.zip` archive via `POST /api/reejudge/v1/admin/problems/{problem_id}/bundles/` (files may live at ZIP root or under `testdata/`):

| Group | Filename Pattern | Purpose |
| :--- | :--- | :--- |
| Sample (`TestGroup 0`) | `<slug>_sample_<idx>.in` & `.out` | Public samples exposed via `/samples/` and sample checks. |
| Non-Subtask (`TestGroup -1`) | `<slug>_<idx>.in` & `.out` | Standard Batch (ICPC or IOI sum scoring). |
| Subtask (`TestGroup 1..K`) | `<slug>_<subtask_id>_<idx>.in` & `.out` | IOI subtask mode (`MinAggregator` + skip-on-fail `SKP`). |
| Functional Grader (optional) | `grader/<lang>/*` (`cpp20`, `c`, `py312`, etc.) | Marks problem as `FUNCTIONAL` (`grader/` files compiled/linked with contestant submission). |
| Output-Only Input-Only (optional) | `<slug>_*.in` + `.out` with `grading_type=OUTPUT_ONLY` | Public `.in` downloadable via `/output-only-inputs/`; submissions send JSON map or ZIP of `.out` files. |
| Interactive Communicator (optional) | `communicator.cpp` or `communicator.py` (root or `helpers/`) | Marks problem as `INTERACTIVE`; verified via `VERIFY_COMMUNICATOR` (`oj:jobs:high`) with read-only `testlib.h` and executed via dual-box `isolate` two-way pipes. |
| Custom Checker (optional) | `scorer.cpp` or `scorer.py` (root or `helpers/`) | Verified asynchronously via `VERIFY_CHECKER` (`oj:jobs:high`). |

Archives are validated against Zip Bombs (streaming decompressed byte limit), Zip Slip (`../`), duplicate paths, and symlinks, repacked with canonical `manifest.json`, and stored immutably by SHA-256.

### Custom Checker Contract

- Executed inside an isolated Checker Box (`TL = 10 s`, `Wall = 15 s`, `ML = 512 MB`, `<testdata>:ro`) with CLI arguments:
  ```text
  <checker> <input_file> <expected_output_file> <contestant_output_file>
  ```
- Accepted stdout formats:
  - `AC`
  - `WA`
  - 2-line Judgels partial format:
    ```text
    OK
    75% optional feedback
    ```
    or `OK\n50`
  - 1-line partial format: `OK 75% optional feedback` or `OK 50`
- Any checker crash, timeout, non-zero exit code, or malformed output resolves safely to `SE` without terminating the worker.

---

## Deployment Runbook (Tutor Plugin & Multi-VM Scaling)

### 1. Open edX Host Node (`tutor-reejudge`)

Install both packages into the Tutor environment and enable the plugin:

```bash
pip install .
pip install ./tutor_plugin
tutor plugins enable reejudge
tutor config save
```

The plugin configures:
- `reejudge-redis` (dedicated Redis 7 container with AOF, `maxmemory 50mb`, `noeviction`, and ACL credentials)
- `reejudge-consumer` (`python manage.py lms reejudge_consume_results --reconcile-interval-sec=15`)
- Optional single-node local worker (`REEJUDGE_ENABLE_LOCAL_WORKER: true`; defaults to `false` for dedicated multi-VM worker scaling).

### 2. Dedicated Linux Worker VMs (`worker/worker-compose.yml`)

For predictable time-limit measurement, deploy **1 `reejudge-worker` container per Linux VM** with `WORKER_CONCURRENCY=1` (increase only when CPU cores and free RAM allow `<= floor(free_ram_mb / 600)`):

```bash
export REDIS_URL="rediss://oj_worker:<worker_password>@<private_redis_host>:6379/0"
export LMS_BASE_URL="https://<your-lms-domain>"
export WORKER_API_KEY="<worker_api_key>"
export WORKER_HMAC_SECRET="<worker_hmac_secret>"
export WORKER_ID="worker-vm-1"
export WORKER_CONCURRENCY=1
export ISOLATE_BOX_ID_OFFSET=0

docker compose -f worker/worker-compose.yml up -d
```

**Network & Security Checklist**:
- Restrict `reejudge-redis` access to a private VPC/VPN/firewall allowlist with TLS + ACL (`oj_worker` has zero access to `FLUSHALL`, `CONFIG`, `KEYS`, or `oj:pending:*`).
- Never expose Redis ports to the public internet.
- If running multiple worker containers on one host, assign disjoint `ISOLATE_BOX_ID_OFFSET` values (e.g. `0`, `200`, `400`).

---

## Empirical Benchmark Suite

See [benchmarks/README.md](benchmarks/README.md) for Experiment A (A/B C++20 PCH compile-time reduction `>= 50%`) and Experiment B (50 → 500 concurrent burst scalability curve with 4 decomposed telemetry metrics and separate container CPU/RAM profiling).
