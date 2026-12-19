pub mod cache;
pub mod hmac_client;
pub mod zip_extract;

use std::fs;
use std::path::{Path, PathBuf};

use crate::contracts::BundleManifest;
use crate::error::WorkerError;
use crate::sandbox::BoxFuture;

pub const MANIFEST_FILENAME: &str = "manifest.json";

pub trait BundleStore: Send + Sync {
    fn ensure_bundle<'a>(
        &'a self,
        problem_id: i64,
        sha256: &'a str,
    ) -> BoxFuture<'a, Result<PathBuf, WorkerError>>;
}

pub fn load_bundle_manifest(bundle_dir: &Path) -> Result<BundleManifest, WorkerError> {
    let manifest_path = bundle_dir.join(MANIFEST_FILENAME);
    let raw = fs::read_to_string(&manifest_path).map_err(|err| {
        WorkerError::Bundle(format!("failed to read {}: {err}", manifest_path.display()))
    })?;
    Ok(serde_json::from_str(&raw)?)
}
