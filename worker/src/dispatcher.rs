use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};

use crate::bundle::{load_bundle_manifest, BundleStore};
use crate::contracts::{
    GradingJobMessage, GradingResultMessage, GradingStatus, JobKind, Telemetry, Verdict,
};
use crate::engine::batch::{BatchEngine, CustomRunRequest, GradeRequest};
use crate::error::WorkerError;
use crate::queue::{QueueClient, QueuedJob, MAX_DELIVERY_ATTEMPTS};

const RESULT_SCHEMA_VERSION: u32 = 1;

pub struct JobDispatcher {
    worker_id: String,
    queue: Arc<dyn QueueClient>,
    bundle_store: Arc<dyn BundleStore>,
    engine: Arc<BatchEngine>,
}

impl JobDispatcher {
    pub fn new(
        worker_id: String,
        queue: Arc<dyn QueueClient>,
        bundle_store: Arc<dyn BundleStore>,
        engine: Arc<BatchEngine>,
    ) -> Self {
        Self {
            worker_id,
            queue,
            bundle_store,
            engine,
        }
    }

    pub fn is_poison_pill(job: &QueuedJob) -> bool {
        job.delivery_count > MAX_DELIVERY_ATTEMPTS
    }

    pub async fn send_dead_letter(&self, job: &QueuedJob) {
        let picked_up_at_ms = now_epoch_ms();
        let dlq_result = self.build_terminal_error_result(
            &job.payload,
            picked_up_at_ms,
            GradingStatus::DeadLetter,
        );
        if let Err(err) = self.queue.send_to_dlq_and_ack(job, &dlq_result).await {
            tracing::error!(error = %err, job_id = %job.payload.job_id, "DLQ publish failed");
        }
    }

    pub async fn handle_job(&self, slot_index: u32, job: QueuedJob) {
        if Self::is_poison_pill(&job) {
            self.send_dead_letter(&job).await;
            return;
        }

        let picked_up_at_ms = now_epoch_ms();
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
                self.build_terminal_error_result(
                    &job.payload,
                    picked_up_at_ms,
                    GradingStatus::SystemError,
                )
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
            JobKind::VerifyChecker => {
                self.execute_verify_program(slot_index, msg, picked_up_at_ms, false)
                    .await
            }
            JobKind::VerifyCommunicator => {
                self.execute_verify_program(slot_index, msg, picked_up_at_ms, true)
                    .await
            }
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
        let outcome = match msg.grading_type.as_str() {
            "BLACKBOX_OUTPUT_ONLY" => self.engine.grade_output_only(slot_index, &req).await?,
            "BLACKBOX_FUNCTIONAL" => self.engine.grade_functional(slot_index, &req).await?,
            "BLACKBOX_INTERACTIVE" => self.engine.grade_interactive(slot_index, &req).await?,
            _ => self.engine.grade_submission(slot_index, &req).await?,
        };
        let telemetry = self.build_telemetry(
            msg,
            picked_up_at_ms,
            outcome.compile_ms,
            outcome.execution_ms,
            outcome.pch_used,
        );

        let mut result = build_base_result(msg, GradingStatus::Graded, telemetry);
        result.custom_run_id = None;
        result.bundle_id = None;
        result.verdict = Some(outcome.verdict);
        result.raw_score = Some(outcome.raw_score);
        result.max_time_ms = Some(outcome.max_time_ms);
        result.max_memory_kb = Some(outcome.max_memory_kb);
        result.details = Some(outcome.details);
        Ok(result)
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
        let outcome = if msg.grading_type == "BLACKBOX_FUNCTIONAL" {
            let sha256 = msg.bundle_sha256.as_deref().ok_or_else(|| {
                WorkerError::InvalidInput("FUNCTIONAL custom run missing bundle_sha256".into())
            })?;
            let bundle_dir = self
                .bundle_store
                .ensure_bundle(msg.problem_id, sha256)
                .await?;
            let manifest = load_bundle_manifest(&bundle_dir)?;
            self.engine
                .run_functional_custom(slot_index, &bundle_dir, &manifest, &req)
                .await?
        } else {
            self.engine.run_custom(slot_index, &req).await?
        };
        let telemetry = self.build_telemetry(
            msg,
            picked_up_at_ms,
            outcome.compile_ms,
            outcome.execution_ms,
            outcome.pch_used,
        );

        let mut result = build_base_result(msg, GradingStatus::Graded, telemetry);
        result.submission_id = None;
        result.grading_run_id = None;
        result.bundle_id = None;
        result.verdict = Some(outcome.verdict);
        result.max_time_ms = Some(outcome.result.time_ms);
        result.max_memory_kb = Some(outcome.result.memory_kb);
        result.custom_run_result = Some(outcome.result);
        Ok(result)
    }

    async fn execute_verify_program(
        &self,
        slot_index: u32,
        msg: &GradingJobMessage,
        picked_up_at_ms: i64,
        is_communicator: bool,
    ) -> Result<GradingResultMessage, WorkerError> {
        let sha256 = msg.bundle_sha256.as_deref().ok_or_else(|| {
            WorkerError::InvalidInput(format!("{:?} job missing bundle_sha256", msg.job_kind))
        })?;
        let bundle_dir = self
            .bundle_store
            .ensure_bundle(msg.problem_id, sha256)
            .await?;
        let manifest = load_bundle_manifest(&bundle_dir)?;

        let outcome = if is_communicator {
            self.engine
                .verify_communicator(slot_index, &bundle_dir, &manifest, &msg.limits)
                .await?
        } else {
            self.engine
                .verify_checker(slot_index, &bundle_dir, &manifest, &msg.limits)
                .await?
        };
        let telemetry = self.build_telemetry(
            msg,
            picked_up_at_ms,
            outcome.compile_ms,
            0,
            outcome.pch_used,
        );

        let mut result = build_base_result(msg, GradingStatus::Graded, telemetry);
        result.submission_id = None;
        result.grading_run_id = None;
        result.custom_run_id = None;
        result.verdict = Some(if outcome.result.passed {
            Verdict::Ac
        } else {
            Verdict::Ce
        });
        result.checker_verification_result = Some(outcome.result);
        Ok(result)
    }

    fn build_terminal_error_result(
        &self,
        msg: &GradingJobMessage,
        picked_up_at_ms: i64,
        status: GradingStatus,
    ) -> GradingResultMessage {
        let telemetry = self.build_telemetry(msg, picked_up_at_ms, 0, 0, false);
        let mut result = build_base_result(msg, status, telemetry);
        result.verdict = Some(Verdict::Se);
        result
    }

    fn build_telemetry(
        &self,
        msg: &GradingJobMessage,
        picked_up_at_ms: i64,
        compile_ms: u64,
        execution_ms: u64,
        pch_used: bool,
    ) -> Telemetry {
        Telemetry {
            enqueued_at_ms: msg.enqueued_at_ms,
            picked_up_at_ms,
            compile_ms,
            execution_ms,
            worker_finished_at_ms: now_epoch_ms(),
            worker_id: self.worker_id.clone(),
            pch_used,
        }
    }
}

fn build_base_result(
    msg: &GradingJobMessage,
    status: GradingStatus,
    telemetry: Telemetry,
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
        verdict: None,
        raw_score: None,
        max_time_ms: None,
        max_memory_kb: None,
        details: None,
        custom_run_result: None,
        checker_verification_result: None,
        telemetry,
    }
}

fn build_idempotency_key(msg: &GradingJobMessage) -> String {
    match msg.job_kind {
        JobKind::Submit => format!(
            "{}:{}",
            msg.submission_id.unwrap_or(0),
            msg.grading_run_id.unwrap_or(0)
        ),
        JobKind::CustomRun => format!("custom:{}", msg.custom_run_id.unwrap_or(0)),
        JobKind::VerifyChecker | JobKind::VerifyCommunicator => {
            format!("bundle:{}", msg.bundle_id.unwrap_or(0))
        }
    }
}

fn now_epoch_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}
