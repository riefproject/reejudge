use redis::aio::MultiplexedConnection;
use redis::{Client, Value};

use crate::contracts::{GradingJobMessage, GradingResultMessage};
use crate::error::WorkerError;
use crate::queue::{
    QueueClient, QueuedJob, CONSUMER_GROUP_WORKERS, PAYLOAD_FIELD, PRIORITY_STREAMS,
    RUNNING_MARKER, STATUS_CACHE_PREFIX, STATUS_CACHE_TTL_SECS, STREAM_DLQ, STREAM_MAXLEN,
    STREAM_RESULTS,
};
use crate::sandbox::BoxFuture;

const RECLAIM_BATCH_COUNT: usize = 10;

pub struct RedisStreamsQueueClient {
    client: Client,
    consumer_name: String,
}

impl RedisStreamsQueueClient {
    pub fn new(redis_url: &str, consumer_name: String) -> Result<Self, WorkerError> {
        let client = Client::open(redis_url)
            .map_err(|err| WorkerError::Queue(format!("invalid Redis URL: {err}")))?;
        Ok(Self {
            client,
            consumer_name,
        })
    }

    async fn connect(&self) -> Result<MultiplexedConnection, WorkerError> {
        self.client
            .get_multiplexed_async_connection()
            .await
            .map_err(|err| WorkerError::Queue(format!("Redis connection failed: {err}")))
    }

    async fn ensure_groups_inner(&self) -> Result<(), WorkerError> {
        let mut conn = self.connect().await?;
        for stream in PRIORITY_STREAMS {
            let res: redis::RedisResult<String> = redis::cmd("XGROUP")
                .arg("CREATE")
                .arg(stream)
                .arg(CONSUMER_GROUP_WORKERS)
                .arg("0")
                .arg("MKSTREAM")
                .query_async(&mut conn)
                .await;
            if let Err(err) = res {
                if !err.to_string().contains("BUSYGROUP") {
                    return Err(WorkerError::Queue(format!(
                        "XGROUP CREATE failed on {stream}: {err}"
                    )));
                }
            }
        }
        Ok(())
    }

    async fn dequeue_next_inner(&self, block_ms: usize) -> Result<Option<QueuedJob>, WorkerError> {
        let mut conn = self.connect().await?;

        for stream in PRIORITY_STREAMS {
            if let Some(job) = self.read_single_stream(&mut conn, stream).await? {
                return Ok(Some(job));
            }
        }

        let value: Value = redis::cmd("XREADGROUP")
            .arg("GROUP")
            .arg(CONSUMER_GROUP_WORKERS)
            .arg(&self.consumer_name)
            .arg("COUNT")
            .arg(1)
            .arg("BLOCK")
            .arg(block_ms)
            .arg("STREAMS")
            .arg(PRIORITY_STREAMS[0])
            .arg(PRIORITY_STREAMS[1])
            .arg(PRIORITY_STREAMS[2])
            .arg(">")
            .arg(">")
            .arg(">")
            .query_async(&mut conn)
            .await
            .map_err(|err| WorkerError::Queue(format!("XREADGROUP block failed: {err}")))?;

        parse_xreadgroup_first(value)
    }

    async fn read_single_stream(
        &self,
        conn: &mut MultiplexedConnection,
        stream: &str,
    ) -> Result<Option<QueuedJob>, WorkerError> {
        let value: Value = redis::cmd("XREADGROUP")
            .arg("GROUP")
            .arg(CONSUMER_GROUP_WORKERS)
            .arg(&self.consumer_name)
            .arg("COUNT")
            .arg(1)
            .arg("STREAMS")
            .arg(stream)
            .arg(">")
            .query_async(conn)
            .await
            .map_err(|err| WorkerError::Queue(format!("XREADGROUP on {stream} failed: {err}")))?;

        parse_xreadgroup_first(value)
    }

    async fn mark_running_inner(&self, job_id: &str) -> Result<(), WorkerError> {
        let mut conn = self.connect().await?;
        let key = format!("{STATUS_CACHE_PREFIX}{job_id}");
        let _: String = redis::cmd("SET")
            .arg(&key)
            .arg(RUNNING_MARKER)
            .arg("EX")
            .arg(STATUS_CACHE_TTL_SECS)
            .query_async(&mut conn)
            .await
            .map_err(|err| WorkerError::Queue(format!("SET {key} failed: {err}")))?;
        Ok(())
    }

    async fn publish_result_and_ack_inner(
        &self,
        stream: &str,
        message_id: &str,
        result: &GradingResultMessage,
    ) -> Result<(), WorkerError> {
        let mut conn = self.connect().await?;
        let serialized = serde_json::to_string(result)?;

        // Always persist result to oj:results BEFORE acknowledging the source job.
        let _: String = redis::cmd("XADD")
            .arg(STREAM_RESULTS)
            .arg("MAXLEN")
            .arg("~")
            .arg(STREAM_MAXLEN)
            .arg("*")
            .arg(PAYLOAD_FIELD)
            .arg(&serialized)
            .query_async(&mut conn)
            .await
            .map_err(|err| WorkerError::Queue(format!("XADD {STREAM_RESULTS} failed: {err}")))?;

        ack_message(&mut conn, stream, message_id).await
    }

    async fn send_to_dlq_and_ack_inner(
        &self,
        job: &QueuedJob,
        result: &GradingResultMessage,
    ) -> Result<(), WorkerError> {
        let mut conn = self.connect().await?;
        let job_json = serde_json::to_string(&job.payload)?;
        let res_json = serde_json::to_string(result)?;

        let _: String = redis::cmd("XADD")
            .arg(STREAM_DLQ)
            .arg("MAXLEN")
            .arg("~")
            .arg(STREAM_MAXLEN)
            .arg("*")
            .arg("stream")
            .arg(&job.stream)
            .arg("message_id")
            .arg(&job.message_id)
            .arg("job_id")
            .arg(&job.payload.job_id)
            .arg("delivery_count")
            .arg(job.delivery_count)
            .arg(PAYLOAD_FIELD)
            .arg(&job_json)
            .query_async(&mut conn)
            .await
            .map_err(|err| WorkerError::Queue(format!("XADD {STREAM_DLQ} failed: {err}")))?;

        let _: String = redis::cmd("XADD")
            .arg(STREAM_RESULTS)
            .arg("MAXLEN")
            .arg("~")
            .arg(STREAM_MAXLEN)
            .arg("*")
            .arg(PAYLOAD_FIELD)
            .arg(&res_json)
            .query_async(&mut conn)
            .await
            .map_err(|err| WorkerError::Queue(format!("XADD {STREAM_RESULTS} failed: {err}")))?;

        ack_message(&mut conn, &job.stream, &job.message_id).await
    }

    async fn reclaim_stale_jobs_inner(
        &self,
        min_idle_ms: u64,
    ) -> Result<Vec<QueuedJob>, WorkerError> {
        let mut conn = self.connect().await?;
        let mut reclaimed = Vec::new();

        for stream in PRIORITY_STREAMS {
            let value: Value = redis::cmd("XAUTOCLAIM")
                .arg(stream)
                .arg(CONSUMER_GROUP_WORKERS)
                .arg(&self.consumer_name)
                .arg(min_idle_ms)
                .arg("0-0")
                .arg("COUNT")
                .arg(RECLAIM_BATCH_COUNT)
                .query_async(&mut conn)
                .await
                .map_err(|err| WorkerError::Queue(format!("XAUTOCLAIM {stream} failed: {err}")))?;

            let raw_entries = parse_xautoclaim_entries(value)?;
            for (msg_id, payload) in raw_entries {
                let delivery_count = fetch_delivery_count(&mut conn, stream, &msg_id).await?;
                reclaimed.push(QueuedJob {
                    stream: stream.to_string(),
                    message_id: msg_id,
                    payload,
                    delivery_count,
                });
            }
        }

        Ok(reclaimed)
    }
}

impl QueueClient for RedisStreamsQueueClient {
    fn ensure_groups(&self) -> BoxFuture<'_, Result<(), WorkerError>> {
        Box::pin(async move { self.ensure_groups_inner().await })
    }

    fn dequeue_next(
        &self,
        block_ms: usize,
    ) -> BoxFuture<'_, Result<Option<QueuedJob>, WorkerError>> {
        Box::pin(async move { self.dequeue_next_inner(block_ms).await })
    }

    fn mark_running<'a>(&'a self, job_id: &'a str) -> BoxFuture<'a, Result<(), WorkerError>> {
        Box::pin(async move { self.mark_running_inner(job_id).await })
    }

    fn publish_result_and_ack<'a>(
        &'a self,
        stream: &'a str,
        message_id: &'a str,
        result: &'a GradingResultMessage,
    ) -> BoxFuture<'a, Result<(), WorkerError>> {
        Box::pin(async move {
            self.publish_result_and_ack_inner(stream, message_id, result)
                .await
        })
    }

    fn send_to_dlq_and_ack<'a>(
        &'a self,
        job: &'a QueuedJob,
        result: &'a GradingResultMessage,
    ) -> BoxFuture<'a, Result<(), WorkerError>> {
        Box::pin(async move { self.send_to_dlq_and_ack_inner(job, result).await })
    }

    fn reclaim_stale_jobs(
        &self,
        min_idle_ms: u64,
    ) -> BoxFuture<'_, Result<Vec<QueuedJob>, WorkerError>> {
        Box::pin(async move { self.reclaim_stale_jobs_inner(min_idle_ms).await })
    }
}

async fn ack_message(
    conn: &mut MultiplexedConnection,
    stream: &str,
    message_id: &str,
) -> Result<(), WorkerError> {
    let _: i64 = redis::cmd("XACK")
        .arg(stream)
        .arg(CONSUMER_GROUP_WORKERS)
        .arg(message_id)
        .query_async(conn)
        .await
        .map_err(|err| WorkerError::Queue(format!("XACK {stream}/{message_id} failed: {err}")))?;
    Ok(())
}

async fn fetch_delivery_count(
    conn: &mut MultiplexedConnection,
    stream: &str,
    message_id: &str,
) -> Result<u64, WorkerError> {
    let value: Value = redis::cmd("XPENDING")
        .arg(stream)
        .arg(CONSUMER_GROUP_WORKERS)
        .arg(message_id)
        .arg(message_id)
        .arg(1)
        .query_async(conn)
        .await
        .map_err(|err| {
            WorkerError::Queue(format!("XPENDING {stream}/{message_id} failed: {err}"))
        })?;

    if let Value::Array(items) = value {
        if let Some(Value::Array(entry)) = items.first() {
            if let Some(Value::Int(count)) = entry.get(3) {
                return Ok((*count).max(1) as u64);
            }
        }
    }
    Ok(1)
}

fn parse_xreadgroup_first(value: Value) -> Result<Option<QueuedJob>, WorkerError> {
    let Value::Array(streams) = value else {
        return Ok(None);
    };
    for stream_item in streams {
        let Value::Array(mut parts) = stream_item else {
            continue;
        };
        if parts.len() < 2 {
            continue;
        }
        let entries_val = parts.remove(1);
        let stream_name = value_to_string(&parts[0])?;
        let Value::Array(entries) = entries_val else {
            continue;
        };
        if let Some(entry) = entries.into_iter().next() {
            if let Some((msg_id, payload)) = parse_stream_entry(entry)? {
                return Ok(Some(QueuedJob {
                    stream: stream_name,
                    message_id: msg_id,
                    payload,
                    delivery_count: 1,
                }));
            }
        }
    }
    Ok(None)
}

fn parse_xautoclaim_entries(value: Value) -> Result<Vec<(String, GradingJobMessage)>, WorkerError> {
    let Value::Array(parts) = value else {
        return Ok(Vec::new());
    };
    let Some(Value::Array(entries)) = parts.get(1) else {
        return Ok(Vec::new());
    };
    let mut parsed = Vec::new();
    for entry in entries {
        if let Some((msg_id, job)) = parse_stream_entry(entry.clone())? {
            parsed.push((msg_id, job));
        }
    }
    Ok(parsed)
}

fn parse_stream_entry(entry: Value) -> Result<Option<(String, GradingJobMessage)>, WorkerError> {
    let Value::Array(mut parts) = entry else {
        return Ok(None);
    };
    if parts.len() < 2 {
        return Ok(None);
    }
    let fields_val = parts.remove(1);
    let msg_id = value_to_string(&parts[0])?;
    let Value::Array(kv) = fields_val else {
        return Ok(None);
    };
    let mut iter = kv.into_iter();
    while let (Some(k), Some(v)) = (iter.next(), iter.next()) {
        if value_to_string(&k)? == PAYLOAD_FIELD {
            let raw_json = value_to_string(&v)?;
            let job: GradingJobMessage = serde_json::from_str(&raw_json)?;
            return Ok(Some((msg_id, job)));
        }
    }
    Ok(None)
}

fn value_to_string(value: &Value) -> Result<String, WorkerError> {
    match value {
        Value::BulkString(bytes) => String::from_utf8(bytes.clone())
            .map_err(|err| WorkerError::Queue(format!("non-UTF8 Redis string: {err}"))),
        Value::SimpleString(s) => Ok(s.clone()),
        Value::Int(i) => Ok(i.to_string()),
        other => Err(WorkerError::Queue(format!(
            "unexpected Redis value type: {other:?}"
        ))),
    }
}
