use std::collections::VecDeque;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use reejudge_worker::bundle::BundleStore;
use reejudge_worker::config::LanguagesConfig;
use reejudge_worker::contracts::{
    CheckerType, GradingJobMessage, GradingResultMessage, GradingStatus, JobKind, JobLimits,
    JobScoring, LanguageCode, ScoringStyle, Verdict,
};
use reejudge_worker::engine::batch::BatchEngine;
use reejudge_worker::error::WorkerError;
use reejudge_worker::pch::stderr_confirms_pch_hit;
use reejudge_worker::queue::{
    QueueClient, QueuedJob, STREAM_JOBS_HIGH, STREAM_JOBS_LOW, STREAM_JOBS_NORMAL,
};
use reejudge_worker::runtime::WorkerRuntime;
use reejudge_worker::sandbox::fake::FakeSandboxFactory;
use reejudge_worker::sandbox::BoxFuture;
use tempfile::TempDir;
use tokio::sync::watch;

struct StaticBundleStore {
    bundle_dir: PathBuf,
}

impl BundleStore for StaticBundleStore {
    fn ensure_bundle<'a>(
        &'a self,
        _problem_id: i64,
        _sha256: &'a str,
    ) -> BoxFuture<'a, Result<PathBuf, WorkerError>> {
        let dir = self.bundle_dir.clone();
        Box::pin(async move { Ok(dir) })
    }
}

#[derive(Default)]
struct MockQueueState {
    high: VecDeque<QueuedJob>,
    normal: VecDeque<QueuedJob>,
    low: VecDeque<QueuedJob>,
    running_marked: Vec<String>,
    published: Vec<(String, String, GradingResultMessage)>,
    dlq: Vec<(QueuedJob, GradingResultMessage)>,
    groups_ensured: bool,
}

struct MockQueueClient {
    state: Arc<Mutex<MockQueueState>>,
}

impl MockQueueClient {
    fn new(state: Arc<Mutex<MockQueueState>>) -> Self {
        Self { state }
    }
}

impl QueueClient for MockQueueClient {
    fn ensure_groups(&self) -> BoxFuture<'_, Result<(), WorkerError>> {
        let state = Arc::clone(&self.state);
        Box::pin(async move {
            state.lock().expect("lock").groups_ensured = true;
            Ok(())
        })
    }

    fn dequeue_next(
        &self,
        _block_ms: usize,
    ) -> BoxFuture<'_, Result<Option<QueuedJob>, WorkerError>> {
        let state = Arc::clone(&self.state);
        Box::pin(async move {
            let next = {
                let mut guard = state.lock().expect("lock");
                guard
                    .high
                    .pop_front()
                    .or_else(|| guard.normal.pop_front())
                    .or_else(|| guard.low.pop_front())
            };
            if next.is_none() {
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
            Ok(next)
        })
    }

    fn mark_running<'a>(&'a self, job_id: &'a str) -> BoxFuture<'a, Result<(), WorkerError>> {
        let state = Arc::clone(&self.state);
        let id = job_id.to_string();
        Box::pin(async move {
            state.lock().expect("lock").running_marked.push(id);
            Ok(())
        })
    }

    fn publish_result_and_ack<'a>(
        &'a self,
        stream: &'a str,
        message_id: &'a str,
        result: &'a GradingResultMessage,
    ) -> BoxFuture<'a, Result<(), WorkerError>> {
        let state = Arc::clone(&self.state);
        let s = stream.to_string();
        let m = message_id.to_string();
        let r = result.clone();
        Box::pin(async move {
            state.lock().expect("lock").published.push((s, m, r));
            Ok(())
        })
    }

    fn send_to_dlq_and_ack<'a>(
        &'a self,
        job: &'a QueuedJob,
        result: &'a GradingResultMessage,
    ) -> BoxFuture<'a, Result<(), WorkerError>> {
        let state = Arc::clone(&self.state);
        let j = job.clone();
        let r = result.clone();
        Box::pin(async move {
            state.lock().expect("lock").dlq.push((j, r));
            Ok(())
        })
    }

    fn reclaim_stale_jobs(
        &self,
        _min_idle_ms: u64,
    ) -> BoxFuture<'_, Result<Vec<QueuedJob>, WorkerError>> {
        Box::pin(async { Ok(Vec::new()) })
    }
}

fn test_languages() -> Arc<LanguagesConfig> {
    let raw = r#"
[languages.C]
source_filename = "main.c"
executable_filename = "main"
compiler = "cc"
compile_args = ["-o", "{output}", "{source}"]
run_command = ["./{executable}"]
max_processes = 1
compile_processes = 16
pch_enabled = false

[languages.CPP20]
source_filename = "main.cpp"
executable_filename = "main"
compiler = "c++"
compile_args = ["-o", "{output}", "{source}"]
run_command = ["./{executable}"]
max_processes = 1
compile_processes = 16
pch_enabled = false

[languages.PY312]
source_filename = "main.py"
executable_filename = "main.py"
compiler = "python3"
compile_args = ["-m", "py_compile", "{source}"]
run_command = ["python3", "{executable}"]
max_processes = 4
compile_processes = 8
pch_enabled = false
"#;
    Arc::new(LanguagesConfig::from_toml_str(raw).expect("langs"))
}

fn make_submit_job(job_id: &str, sub_id: i64, run_id: i64, source: &str) -> GradingJobMessage {
    GradingJobMessage {
        schema_version: 1,
        job_id: job_id.to_string(),
        job_kind: JobKind::Submit,
        submission_id: Some(sub_id),
        grading_run_id: Some(run_id),
        custom_run_id: None,
        bundle_id: None,
        grading_type: "BLACKBOX_BATCH".to_string(),
        problem_id: 107,
        bundle_sha256: Some("a".repeat(64)),
        language: LanguageCode::Py312,
        source_code: source.to_string(),
        custom_input: None,
        limits: JobLimits {
            time_limit_ms: 2000,
            memory_limit_kb: 262_144,
            wall_time_limit_ms: 5000,
            compile_time_limit_ms: 10_000,
            compile_memory_limit_kb: 524_288,
        },
        scoring: JobScoring {
            style: ScoringStyle::Ioi,
            max_score: 100.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        enqueued_at_ms: 1_766_078_400_000,
    }
}

fn prepare_bundle_dir(root: &Path) -> PathBuf {
    let dir = root.join("bundle");
    fs::create_dir_all(&dir).expect("mkdir");
    fs::write(
        dir.join("manifest.json"),
        r#"{"schema_version":1,"mode":"BATCH","subtasks":[],"test_groups":[{"id":-1,"test_cases":[{"case_index":1,"input":"p_1.in","output":"p_1.out","subtask_ids":[-1]}]}],"custom_scorer":null}"#,
    )
    .expect("manifest");
    fs::write(dir.join("p_1.in"), b"5\n").expect("in");
    fs::write(dir.join("p_1.out"), b"10\n").expect("out");
    dir
}

#[tokio::test]
async fn worker_loop_respects_priority_poison_pill_dlq_and_telemetry() {
    let tmp = TempDir::new().expect("tmp");
    let bundle_dir = prepare_bundle_dir(tmp.path());

    let state = Arc::new(Mutex::new(MockQueueState::default()));
    {
        let mut g = state.lock().expect("lock");
        g.low.push_back(QueuedJob {
            stream: STREAM_JOBS_LOW.into(),
            message_id: "1-0".into(),
            payload: make_submit_job("job-low", 1, 1, "print(int(input()) * 2)\n"),
            delivery_count: 1,
        });
        g.normal.push_back(QueuedJob {
            stream: STREAM_JOBS_NORMAL.into(),
            message_id: "2-0".into(),
            payload: make_submit_job("job-normal", 2, 2, "print(int(input()) * 2)\n"),
            delivery_count: 1,
        });
        g.high.push_back(QueuedJob {
            stream: STREAM_JOBS_HIGH.into(),
            message_id: "3-0".into(),
            payload: make_submit_job("job-high", 3, 3, "print(int(input()) * 2)\n"),
            delivery_count: 1,
        });
        g.low.push_back(QueuedJob {
            stream: STREAM_JOBS_LOW.into(),
            message_id: "4-0".into(),
            payload: make_submit_job("job-poison", 4, 4, "print(0)\n"),
            delivery_count: 4,
        });
    }

    let queue = Arc::new(MockQueueClient::new(Arc::clone(&state)));
    let store = Arc::new(StaticBundleStore { bundle_dir });
    let sandbox_factory = Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let engine = Arc::new(BatchEngine::new(
        sandbox_factory,
        test_languages(),
        PathBuf::from("/nonexistent-pch"),
    ));
    let runtime = Arc::new(WorkerRuntime::new(
        "worker-test-0".into(),
        1,
        queue,
        store,
        engine,
    ));

    let (tx, rx) = watch::channel(false);
    let run_handle = tokio::spawn(Arc::clone(&runtime).run(rx, Duration::from_secs(5)));

    for _ in 0..100 {
        let done = {
            let g = state.lock().expect("lock");
            g.published.len() == 3 && g.dlq.len() == 1
        };
        if done {
            break;
        }
        tokio::time::sleep(Duration::from_millis(30)).await;
    }

    let _ = tx.send(true);
    run_handle.await.expect("join").expect("runtime ok");

    let g = state.lock().expect("lock");
    assert!(g.groups_ensured);
    let published_ids: Vec<&str> = g
        .published
        .iter()
        .map(|(_, _, res)| res.job_id.as_str())
        .collect();
    assert_eq!(published_ids, vec!["job-high", "job-normal", "job-low"]);
    assert_eq!(g.running_marked, vec!["job-high", "job-normal", "job-low"]);

    let first_res = &g.published[0].2;
    assert_eq!(first_res.status, GradingStatus::Graded);
    assert_eq!(first_res.verdict, Some(Verdict::Ac));
    assert_eq!(first_res.raw_score, Some(100.0));
    assert_eq!(first_res.idempotency_key, "3:3");
    assert_eq!(first_res.telemetry.worker_id, "worker-test-0");
    assert!(first_res.telemetry.picked_up_at_ms >= first_res.telemetry.enqueued_at_ms);
    assert!(first_res.telemetry.worker_finished_at_ms >= first_res.telemetry.picked_up_at_ms);

    assert_eq!(g.dlq.len(), 1);
    assert_eq!(g.dlq[0].0.payload.job_id, "job-poison");
    assert_eq!(g.dlq[0].1.status, GradingStatus::DeadLetter);
    assert_eq!(g.dlq[0].1.verdict, Some(Verdict::Se));
}

#[tokio::test]
async fn graceful_shutdown_drains_in_flight_job_before_exiting() {
    let tmp = TempDir::new().expect("tmp");
    let bundle_dir = prepare_bundle_dir(tmp.path());

    let state = Arc::new(Mutex::new(MockQueueState::default()));
    state.lock().expect("lock").high.push_back(QueuedJob {
        stream: STREAM_JOBS_HIGH.into(),
        message_id: "9-0".into(),
        payload: make_submit_job(
            "job-slow",
            9,
            9,
            "import time\ntime.sleep(0.25)\nprint(int(input()) * 2)\n",
        ),
        delivery_count: 1,
    });

    let queue = Arc::new(MockQueueClient::new(Arc::clone(&state)));
    let store = Arc::new(StaticBundleStore { bundle_dir });
    let sandbox_factory = Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let engine = Arc::new(BatchEngine::new(
        sandbox_factory,
        test_languages(),
        PathBuf::from("/nonexistent-pch"),
    ));
    let runtime = Arc::new(WorkerRuntime::new(
        "worker-drain-0".into(),
        1,
        queue,
        store,
        engine,
    ));

    let (tx, rx) = watch::channel(false);
    let run_handle = tokio::spawn(Arc::clone(&runtime).run(rx, Duration::from_secs(5)));

    // Wait until the slow job is picked up, then signal shutdown mid-flight.
    for _ in 0..50 {
        if !state.lock().expect("lock").running_marked.is_empty() {
            break;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    let _ = tx.send(true);

    run_handle.await.expect("join").expect("drained cleanly");
    let g = state.lock().expect("lock");
    assert_eq!(g.published.len(), 1);
    assert_eq!(g.published[0].2.job_id, "job-slow");
    assert_eq!(g.published[0].2.verdict, Some(Verdict::Ac));
}

#[test]
fn pch_stderr_parser_distinguishes_hit_from_miss() {
    let gch = Path::new("/opt/reejudge/pch/bits/stdc++.h.gch");
    assert!(stderr_confirms_pch_hit(
        "! /opt/reejudge/pch/bits/stdc++.h.gch\n. /usr/include/stdio.h\n",
        gch
    ));
    assert!(!stderr_confirms_pch_hit(
        "x /opt/reejudge/pch/bits/stdc++.h.gch\n. /usr/include/c++/13/iostream\n",
        gch
    ));
}
