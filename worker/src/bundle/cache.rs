use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::SystemTime;

use tokio::sync::Mutex as AsyncMutex;
use uuid::Uuid;

use crate::bundle::hmac_client::HmacBundleClient;
use crate::bundle::zip_extract::{extract_verified_zip, verify_sha256, ZipExtractLimits};
use crate::bundle::BundleStore;
use crate::error::WorkerError;
use crate::sandbox::BoxFuture;

const LRU_MARKER_FILE: &str = ".lru_touch";

type FlightKey = (i64, String);

#[derive(Clone)]
pub struct LocalBundleCache {
    cache_dir: PathBuf,
    max_cache_bytes: u64,
    client: HmacBundleClient,
    zip_limits: ZipExtractLimits,
    in_flight: Arc<Mutex<HashMap<FlightKey, Arc<AsyncMutex<()>>>>>,
}

impl LocalBundleCache {
    pub fn new(
        cache_dir: PathBuf,
        max_cache_bytes: u64,
        client: HmacBundleClient,
        zip_limits: ZipExtractLimits,
    ) -> Self {
        Self {
            cache_dir,
            max_cache_bytes,
            client,
            zip_limits,
            in_flight: Arc::new(Mutex::new(HashMap::new())),
        }
    }

    fn target_dir(&self, problem_id: i64, sha256: &str) -> PathBuf {
        self.cache_dir
            .join(problem_id.to_string())
            .join(sha256.to_ascii_lowercase())
    }

    fn lock_for_key(&self, key: FlightKey) -> Result<Arc<AsyncMutex<()>>, WorkerError> {
        let mut map = self
            .in_flight
            .lock()
            .map_err(|_| WorkerError::Bundle("bundle single-flight mutex poisoned".into()))?;
        Ok(map
            .entry(key)
            .or_insert_with(|| Arc::new(AsyncMutex::new(())))
            .clone())
    }

    async fn ensure_bundle_inner(
        &self,
        problem_id: i64,
        sha256: &str,
    ) -> Result<PathBuf, WorkerError> {
        let normalized_sha = sha256.to_ascii_lowercase();
        let target = self.target_dir(problem_id, &normalized_sha);
        if target.is_dir() {
            touch_lru_marker(&target);
            return Ok(target);
        }

        let key_lock = self.lock_for_key((problem_id, normalized_sha.clone()))?;
        let _guard = key_lock.lock().await;

        if target.is_dir() {
            touch_lru_marker(&target);
            return Ok(target);
        }

        let parent = self.cache_dir.join(problem_id.to_string());
        fs::create_dir_all(&parent)?;

        let zip_bytes = self
            .client
            .download_bundle(
                problem_id,
                &normalized_sha,
                self.zip_limits.max_archive_bytes,
            )
            .await?;
        verify_sha256(&zip_bytes, &normalized_sha)?;

        let tmp_dir = parent.join(format!(".tmp.{}", Uuid::new_v4()));
        extract_verified_zip(&zip_bytes, &tmp_dir, self.zip_limits)?;

        if let Err(err) = fs::rename(&tmp_dir, &target) {
            let _ = fs::remove_dir_all(&tmp_dir);
            if !target.is_dir() {
                return Err(WorkerError::Bundle(format!(
                    "atomic rename failed for bundle {}: {err}",
                    target.display()
                )));
            }
        }

        touch_lru_marker(&target);
        evict_lru_if_needed(&self.cache_dir, self.max_cache_bytes, &target)?;
        Ok(target)
    }
}

impl BundleStore for LocalBundleCache {
    fn ensure_bundle<'a>(
        &'a self,
        problem_id: i64,
        sha256: &'a str,
    ) -> BoxFuture<'a, Result<PathBuf, WorkerError>> {
        Box::pin(async move { self.ensure_bundle_inner(problem_id, sha256).await })
    }
}

fn touch_lru_marker(bundle_dir: &Path) {
    let _ = fs::write(bundle_dir.join(LRU_MARKER_FILE), b"");
}

struct CachedBundleEntry {
    path: PathBuf,
    size_bytes: u64,
    last_used: SystemTime,
}

fn evict_lru_if_needed(
    cache_root: &Path,
    max_cache_bytes: u64,
    protected_dir: &Path,
) -> Result<(), WorkerError> {
    if max_cache_bytes == 0 || !cache_root.exists() {
        return Ok(());
    }

    let mut entries = collect_cached_bundles(cache_root)?;
    let mut total_bytes: u64 = entries.iter().map(|e| e.size_bytes).sum();
    if total_bytes <= max_cache_bytes {
        return Ok(());
    }

    entries.sort_by_key(|e| e.last_used);
    for entry in entries {
        if total_bytes <= max_cache_bytes {
            break;
        }
        if entry.path == protected_dir {
            continue;
        }
        if fs::remove_dir_all(&entry.path).is_ok() {
            total_bytes = total_bytes.saturating_sub(entry.size_bytes);
        }
    }
    Ok(())
}

fn collect_cached_bundles(cache_root: &Path) -> Result<Vec<CachedBundleEntry>, WorkerError> {
    let mut bundles = Vec::new();
    for prob_entry in fs::read_dir(cache_root)? {
        let prob_path = prob_entry?.path();
        if !prob_path.is_dir() {
            continue;
        }
        for sha_entry in fs::read_dir(&prob_path)? {
            let sha_entry = sha_entry?;
            let name = sha_entry.file_name();
            if name.to_string_lossy().starts_with(".tmp.") {
                continue;
            }
            let path = sha_entry.path();
            if !path.is_dir() {
                continue;
            }
            let size_bytes = dir_size_bytes(&path)?;
            let last_used = bundle_last_used(&path);
            bundles.push(CachedBundleEntry {
                path,
                size_bytes,
                last_used,
            });
        }
    }
    Ok(bundles)
}

fn bundle_last_used(bundle_dir: &Path) -> SystemTime {
    let marker = bundle_dir.join(LRU_MARKER_FILE);
    fs::metadata(&marker)
        .and_then(|m| m.modified())
        .or_else(|_| fs::metadata(bundle_dir).and_then(|m| m.modified()))
        .unwrap_or(SystemTime::UNIX_EPOCH)
}

fn dir_size_bytes(dir: &Path) -> Result<u64, WorkerError> {
    let mut total = 0u64;
    for entry in fs::read_dir(dir)? {
        let path = entry?.path();
        if path.is_dir() {
            total = total.saturating_add(dir_size_bytes(&path)?);
        } else if let Ok(meta) = fs::metadata(&path) {
            total = total.saturating_add(meta.len());
        }
    }
    Ok(total)
}
