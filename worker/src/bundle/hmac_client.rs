use std::time::{Duration, SystemTime, UNIX_EPOCH};

use hmac::{Hmac, Mac};
use reqwest::Client;
use sha2::Sha256;

use crate::error::WorkerError;

type HmacSha256 = Hmac<Sha256>;

pub const HEADER_AUTHORIZATION: &str = "Authorization";
pub const HEADER_TIMESTAMP: &str = "X-Reejudge-Timestamp";
pub const HEADER_SIGNATURE: &str = "X-Reejudge-Signature";
const DOWNLOAD_TIMEOUT_SECS: u64 = 30;

#[derive(Debug, Clone)]
pub struct HmacBundleClient {
    http: Client,
    base_url: String,
    api_key: String,
    hmac_secret: String,
}

impl HmacBundleClient {
    pub fn new(
        base_url: String,
        api_key: String,
        hmac_secret: String,
    ) -> Result<Self, WorkerError> {
        let http = Client::builder()
            .timeout(Duration::from_secs(DOWNLOAD_TIMEOUT_SECS))
            .build()
            .map_err(|err| WorkerError::Bundle(format!("failed to build HTTP client: {err}")))?;
        Ok(Self {
            http,
            base_url: base_url.trim_end_matches('/').to_string(),
            api_key,
            hmac_secret,
        })
    }

    pub async fn download_bundle(
        &self,
        problem_id: i64,
        sha256: &str,
        max_archive_bytes: usize,
    ) -> Result<Vec<u8>, WorkerError> {
        let path = build_bundle_path(problem_id, sha256);
        let timestamp = current_unix_epoch_secs()?;
        let signature = sign_worker_request("GET", &path, timestamp, &self.hmac_secret)?;
        let url = format!("{}{}", self.base_url, path);

        let response = self
            .http
            .get(&url)
            .header(HEADER_AUTHORIZATION, format!("Bearer {}", self.api_key))
            .header(HEADER_TIMESTAMP, timestamp.to_string())
            .header(HEADER_SIGNATURE, signature)
            .send()
            .await
            .map_err(|err| WorkerError::Bundle(format!("bundle download request failed: {err}")))?;

        let status = response.status();
        if !status.is_success() {
            return Err(WorkerError::Bundle(format!(
                "bundle download returned HTTP {status} for {path}"
            )));
        }

        if let Some(content_len) = response.content_length() {
            if content_len > max_archive_bytes as u64 {
                return Err(WorkerError::Bundle(format!(
                    "bundle archive size {content_len} exceeds limit {max_archive_bytes}"
                )));
            }
        }

        let bytes = response
            .bytes()
            .await
            .map_err(|err| WorkerError::Bundle(format!("failed reading bundle body: {err}")))?;
        if bytes.len() > max_archive_bytes {
            return Err(WorkerError::Bundle(format!(
                "bundle archive size {} exceeds limit {max_archive_bytes}",
                bytes.len()
            )));
        }
        Ok(bytes.to_vec())
    }
}

pub fn build_bundle_path(problem_id: i64, sha256: &str) -> String {
    format!(
        "/api/reejudge/v1/worker/problems/{problem_id}/bundle/{}/",
        sha256.to_ascii_lowercase()
    )
}

pub fn build_canonical_string(
    method: &str,
    path: &str,
    timestamp: i64,
) -> Result<String, WorkerError> {
    if !path.ends_with('/') {
        return Err(WorkerError::Bundle(format!(
            "canonical worker path must end with '/': '{path}'"
        )));
    }
    Ok(format!(
        "{}\n{path}\n{timestamp}",
        method.to_ascii_uppercase()
    ))
}

pub fn sign_worker_request(
    method: &str,
    path: &str,
    timestamp: i64,
    hmac_secret: &str,
) -> Result<String, WorkerError> {
    let canonical = build_canonical_string(method, path, timestamp)?;
    let mut mac = HmacSha256::new_from_slice(hmac_secret.as_bytes())
        .map_err(|err| WorkerError::Bundle(format!("invalid HMAC key: {err}")))?;
    mac.update(canonical.as_bytes());
    Ok(hex::encode(mac.finalize().into_bytes()))
}

fn current_unix_epoch_secs() -> Result<i64, WorkerError> {
    let duration = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|err| WorkerError::Bundle(format!("system clock error: {err}")))?;
    Ok(duration.as_secs() as i64)
}
