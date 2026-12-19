use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use tokio::sync::{watch, Semaphore};
use tokio::task::JoinSet;

use crate::bundle::{load_bundle_manifest, BundleStore};
use crate::contracts::{
    GradingJobMessage, GradingResultMessage, GradingStatus, JobKind, Telemetry, Verdict,
};
use crate::engine::batch::{BatchEngine, CustomRunRequest, GradeRequest};
use crate::error::WorkerError;
use crate::queue::{QueueClient, QueuedJob, MAX_DELIVERY_ATTEMPTS, RECLAIM_MIN_IDLE_MS};

const DEQUEUE_BLOCK_MS: usize = 2_000;
const REAPER_INTERVAL_SECS: u64 = 30;
const RESULT_SCHEMA_VERSION: u32 = 1;

struct SlotPool {
    free: Mutex<Vec<u32>>,
}

impl SlotPool {
    fn new(concurrency: usize) -> Self {
        let slots = (0..concurrency as u32).rev().collect();
        Self {
            free: Mutex::new(slots),
        }
    }

    fn acquire(&self) -> u32 {
        self.free
            .lock()
            .ok()
            .and_then(|mut guard| guard.pop())
            .unwrap_or(0)
    }

    fn release(&self, slot: u32) {
        if let Ok(mut guard) = self.free.lock() {
            guard.push(slot);
        }
    }
}

pub struct WorkerRuntime {
    worker_id: String,
    concurrency: usize,
    queue: Arc<dyn QueueClient>,
    bundle_store: Arc<dyn BundleStore>,
    engine: Arc<BatchEngine>,
    slots: Arc<SlotPool>,
}

impl WorkerRuntime {
    pub fn new(
        worker_id: String,
        concurrency: usize,
        queue: Arc<dyn QueueClient>,
        bundle_store: Arc<dyn BundleStore>,
        engine: Arc<BatchEngine>,
    ) -> Self {
        let safe_concurrency = concurrency.max(1);
        Self {
            worker_id,
            concurrency: safe_concurrency,
            queue,
            bundle_store,
            engine,
            slots: Arc::new(SlotPool::new(safe_concurrency)),
        }
    }

    pub async fn run(
        self: Arc<Self>,
        mut shutdown: watch::Receiver<bool>,
        shutdown_timeout: Duration,
    ) -> Result<(), WorkerError> {
        self.queue.ensure_groups().await?;

        let semaphore = Arc::new(Semaphore::new(self.concurrency));
        let mut in_flight: JoinSet<()> = JoinSet::new();

        let reaper_handle = self.spawn_reaper(Arc::clone(&semaphore), shutdown.clone());

        while !*shutdown.borrow() {
            let permit = tokio::select! {
                _ = shutdown.changed() => break,
                acquired = Arc::clone(&semaphore).acquire_owned() => match acquired {
                    Ok(p) => p,
                    Err(_) => break,
                },
            };

            let maybe_job = tokio::select! {
                _ = shutdown.changed() => {
                    drop(permit);
                    break;
                }
                res = self.queue.dequeue_next(DEQUEUE_BLOCK_MS) => match res {
                    Ok(job) => job,
                    Err(err) => {
                        tracing::error!(error = %err, "dequeue failed; backing off");
                        drop(permit);
                        tokio::time::sleep(Duration::from_millis(250)).await;
                        continue;
                    }
                },
            };

            let Some(job) = maybe_job else {
                drop(permit);
                continue;
            };

            let runtime = Arc::clone(&self);
            let slot_index = self.slots.acquire();
            in_flight.spawn(async move {
                runtime.handle_job(slot_index, job).await;
                runtime.slots.release(slot_index);
                drop(permit);
            });
        }

        let _ = reaper_handle.await;
        drain_in_flight(&mut in_flight, shutdown_timeout).await;
        Ok(())
    }

    fn spawn_reaper(
        self: &Arc<Self>,
        semaphore: Arc<Semaphore>,
        mut shutdown: watch::Receiver<bool>,
    ) -> tokio::task::JoinHandle<()> {
        let runtime = Arc::clone(self);
        tokio::spawn(async move {
            let mut interval = tokio::time::interval(Duration::from_secs(REAPER_INTERVAL_SECS));
            interval.tick().await;
            loop {
                tokio::select! {
                    _ = shutdown.changed() => break,
                    _ = interval.tick() => {
                        runtime.reap_once(&semaphore).await;
                    }
                }
            }
        })
    }

    async fn reap_once(&self, semaphore: &Arc<Semaphore>) {
        let Ok(reclaimed) = self.queue.reclaim_stale_jobs(RECLAIM_MIN_IDLE_MS).await else {
            return;
        };
        for job in reclaimed {
            if job.delivery_count > MAX_DELIVERY_ATTEMPTS {
                let picked_up = now_epoch_ms();
                let dlq_result = build_dead_letter_result(&job.payload, &self.worker_id, picked_up);
                if let Err(err) = self.queue.send_to_dlq_and_ack(&job, &dlq_result).await {
                    tracing::error!(error = %err, job_id = %job.payload.job_id, "DLQ publish failed");
                }
                continue;
            }
            if let Ok(permit) = Arc::clone(semaphore).acquire_owned().await {
                let slot_index = self.slots.acquire();
                self.handle_job(slot_index, job).await;
                self.slots.release(slot_index);
                drop(permit);
            }
        }
    }

    pub async fn handle_job(&self, slot_index: u32, job: QueuedJob) {
        let picked_up_at_ms = now_epoch_ms();

        if job.delivery_count > MAX_DELIVERY_ATTEMPTS {
            let dlq_res = build_dead_letter_result(&job.payload, &self.worker_id, picked_up_at_ms);
            if let Err(err) = self.queue.send_to_dlq_and_ack(&job, &dlq_res).await {
                tracing::error!(error = %err, job_id = %job.payload.job_id, "DLQ publish failed");
            }
            return;
        }

        if let Err(err) = self.queue.mark_running(&job.payload.job_id).await {
            tracing::warn!(error = %err, job_id = %job.payload.job_id, "mark_running failed");
        }

        let result = match self
            .execute_job(slot_index, &job.payload, picked_up_at_ms)
            .await
        {
            Ok(res) => res,
            Err(err) => {
                tracing::error!(error = %err, job_id = %job.payload.job_id, "job execution failed");
                build_system_error_result(&job.payload, &self.worker_id, picked_up_at_ms)
            }
        };

        if let Err(err) = self
            .queue
            .publish_result_and_ack(&job.stream, &job.message_id, &result)
            .await
        {
            tracing::error!(
                error = %err,
                job_id = %job.payload.job_id,
                "publish_result_and_ack failed"
            );
        }
    }

    async fn execute_job(
        &self,
        slot_index: u32,
        msg: &GradingJobMessage,
        picked_up_at_ms: i64,
    ) -> Result<GradingResultMessage, WorkerError> {
        match msg.job_kind {
            JobKind::Submit => self.execute_submit(slot_index, msg, picked_up_at_ms).await,
            JobKind::CustomRun => {
                self.execute_custom_run(slot_index, msg, picked_up_at_ms)
                    .await
            }
            JobKind::VerifyChecker => Err(WorkerError::Checker(
                "custom checker verification is not enabled in this build".into(),
            )),
        }
    }

    async fn execute_submit(
        &self,
        slot_index: u32,
        msg: &GradingJobMessage,
        picked_up_at_ms: i64,
    ) -> Result<GradingResultMessage, WorkerError> {
        let sha256 = msg
            .bundle_sha256
            .as_deref()
            .ok_or_else(|| WorkerError::InvalidInput("SUBMIT job missing bundle_sha256".into()))?;
        let bundle_dir = self
            .bundle_store
            .ensure_bundle(msg.problem_id, sha256)
            .await?;
        let manifest = load_bundle_manifest(&bundle_dir)?;

        let req = GradeRequest {
            language: msg.language,
            source_code: msg.source_code.clone(),
            limits: msg.limits.clone(),
            scoring: msg.scoring.clone(),
            bundle_dir,
            manifest,
        };
        let outcome = self.engine.grade_submission(slot_index, &req).await?;
        let finished_at_ms = now_epoch_ms();

        Ok(GradingResultMessage {
            schema_version: RESULT_SCHEMA_VERSION,
            job_id: msg.job_id.clone(),
            idempotency_key: build_idempotency_key(msg),
            job_kind: msg.job_kind,
            submission_id: msg.submission_id,
            grading_run_id: msg.grading_run_id,
            custom_run_id: None,
            bundle_id: None,
            status: GradingStatus::Graded,
            verdict: Some(outcome.verdict),
            raw_score: Some(outcome.raw_score),
            max_time_ms: Some(outcome.max_time_ms),
            max_memory_kb: Some(outcome.max_memory_kb),
            details: Some(outcome.details),
            custom_run_result: None,
            checker_verification_result: None,
            telemetry: Telemetry {
                enqueued_at_ms: msg.enqueued_at_ms,
                picked_up_at_ms,
                compile_ms: outcome.compile_ms,
                execution_ms: outcome.execution_ms,
                worker_finished_at_ms: finished_at_ms,
                worker_id: self.worker_id.clone(),
                pch_used: outcome.pch_used,
            },
        })
    }

    async fn execute_custom_run(
        &self,
        slot_index: u32,
        msg: &GradingJobMessage,
        picked_up_at_ms: i64,
    ) -> Result<GradingResultMessage, WorkerError> {
        let req = CustomRunRequest {
            language: msg.language,
            source_code: msg.source_code.clone(),
            custom_input: msg.custom_input.clone().unwrap_or_default(),
            limits: msg.limits.clone(),
        };
        let outcome = self.engine.run_custom(slot_index, &req).await?;
        let finished_at_ms = now_epoch_ms();

        Ok(GradingResultMessage {
            schema_version: RESULT_SCHEMA_VERSION,
            job_id: msg.job_id.clone(),
            idempotency_key: build_idempotency_key(msg),
            job_kind: msg.job_kind,
            submission_id: None,
            grading_run_id: None,
            custom_run_id: msg.custom_run_id,
            bundle_id: None,
            status: GradingStatus::Graded,
            verdict: Some(outcome.verdict),
            raw_score: None,
            max_time_ms: Some(outcome.result.time_ms),
            max_memory_kb: Some(outcome.result.memory_kb),
            details: None,
            custom_run_result: Some(outcome.result),
            checker_verification_result: None,
            telemetry: Telemetry {
                enqueued_at_ms: msg.enqueued_at_ms,
                picked_up_at_ms,
                compile_ms: outcome.compile_ms,
                execution_ms: outcome.execution_ms,
                worker_finished_at_ms: finished_at_ms,
                worker_id: self.worker_id.clone(),
                pch_used: outcome.pch_used,
            },
        })
    }
}

async fn drain_in_flight(in_flight: &mut JoinSet<()>, timeout: Duration) {
    let _ = tokio::time::timeout(timeout, async {
        while in_flight.join_next().await.is_some() {}
    })
    .await;
}

fn build_idempotency_key(msg: &GradingJobMessage) -> String {
    match msg.job_kind {
        JobKind::Submit => format!(
            "{}:{}",
            msg.submission_id.unwrap_or(0),
            msg.grading_run_id.unwrap_or(0)
        ),
        JobKind::CustomRun => format!("custom:{}", msg.custom_run_id.unwrap_or(0)),
        JobKind::VerifyChecker => format!("bundle:{}", msg.bundle_id.unwrap_or(0)),
    }
}

fn build_dead_letter_result(
    msg: &GradingJobMessage,
    worker_id: &str,
    picked_up_at_ms: i64,
) -> GradingResultMessage {
    build_terminal_error_result(msg, worker_id, picked_up_at_ms, GradingStatus::DeadLetter)
}

fn build_system_error_result(
    msg: &GradingJobMessage,
    worker_id: &str,
    picked_up_at_ms: i64,
) -> GradingResultMessage {
    build_terminal_error_result(msg, worker_id, picked_up_at_ms, GradingStatus::SystemError)
}

fn build_terminal_error_result(
    msg: &GradingJobMessage,
    worker_id: &str,
    picked_up_at_ms: i64,
    status: GradingStatus,
) -> GradingResultMessage {
    GradingResultMessage {
        schema_version: RESULT_SCHEMA_VERSION,
        job_id: msg.job_id.clone(),
        idempotency_key: build_idempotency_key(msg),
        job_kind: msg.job_kind,
        submission_id: msg.submission_id,
        grading_run_id: msg.grading_run_id,
        custom_run_id: msg.custom_run_id,
        bundle_id: msg.bundle_id,
        status,
        verdict: Some(Verdict::Se),
        raw_score: None,
        max_time_ms: None,
        max_memory_kb: None,
        details: None,
        custom_run_result: None,
        checker_verification_result: None,
        telemetry: Telemetry {
            enqueued_at_ms: msg.enqueued_at_ms,
            picked_up_at_ms,
            compile_ms: 0,
            execution_ms: 0,
            worker_finished_at_ms: now_epoch_ms(),
            worker_id: worker_id.to_string(),
            pch_used: false,
        },
    }
}

fn now_epoch_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}
