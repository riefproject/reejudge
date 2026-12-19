use redis::Value;

use crate::contracts::GradingJobMessage;
use crate::error::WorkerError;
use crate::queue::{QueuedJob, PAYLOAD_FIELD};

pub(crate) fn parse_xreadgroup_first(value: Value) -> Result<Option<QueuedJob>, WorkerError> {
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

pub(crate) fn parse_xautoclaim_entries(
    value: Value,
) -> Result<Vec<(String, GradingJobMessage)>, WorkerError> {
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

pub(crate) fn parse_xpending_delivery_count(value: Value) -> u64 {
    if let Value::Array(items) = value {
        if let Some(Value::Array(entry)) = items.first() {
            if let Some(Value::Int(count)) = entry.get(3) {
                return (*count).max(1) as u64;
            }
        }
    }
    1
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
