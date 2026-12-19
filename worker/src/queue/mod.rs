mod parser;
pub mod redis_streams;

use crate::contracts::{GradingJobMessage, GradingResultMessage};
use crate::error::WorkerError;
use crate::sandbox::BoxFuture;

pub const STREAM_JOBS_HIGH: &str = "oj:jobs:high";
pub const STREAM_JOBS_NORMAL: &str = "oj:jobs:normal";
pub const STREAM_JOBS_LOW: &str = "oj:jobs:low";
pub const STREAM_RESULTS: &str = "oj:results";
pub const STREAM_DLQ: &str = "oj:jobs:dlq";
pub const CONSUMER_GROUP_WORKERS: &str = "workers";
pub const STATUS_CACHE_PREFIX: &str = "oj:status_cache:";
pub const PAYLOAD_FIELD: &str = "payload";
pub const RUNNING_MARKER: &str = "RUNNING";
pub const STATUS_CACHE_TTL_SECS: u64 = 180;
pub const STREAM_MAXLEN: usize = 10_000;
pub const RECLAIM_MIN_IDLE_MS: u64 = 120_000;
pub const MAX_DELIVERY_ATTEMPTS: u64 = 3;

pub const PRIORITY_STREAMS: [&str; 3] = [STREAM_JOBS_HIGH, STREAM_JOBS_NORMAL, STREAM_JOBS_LOW];

#[derive(Debug, Clone)]
pub struct QueuedJob {
    pub stream: String,
    pub message_id: String,
    pub payload: GradingJobMessage,
    pub delivery_count: u64,
}

pub trait QueueClient: Send + Sync {
    fn ensure_groups(&self) -> BoxFuture<'_, Result<(), WorkerError>>;

    fn dequeue_next(
        &self,
        block_ms: usize,
    ) -> BoxFuture<'_, Result<Option<QueuedJob>, WorkerError>>;

    fn mark_running<'a>(&'a self, job_id: &'a str) -> BoxFuture<'a, Result<(), WorkerError>>;

    fn publish_result_and_ack<'a>(
        &'a self,
        stream: &'a str,
        message_id: &'a str,
        result: &'a GradingResultMessage,
    ) -> BoxFuture<'a, Result<(), WorkerError>>;

    fn send_to_dlq_and_ack<'a>(
        &'a self,
        job: &'a QueuedJob,
        result: &'a GradingResultMessage,
    ) -> BoxFuture<'a, Result<(), WorkerError>>;

    fn reclaim_stale_jobs(
        &self,
        min_idle_ms: u64,
    ) -> BoxFuture<'_, Result<Vec<QueuedJob>, WorkerError>>;
}
