use std::collections::HashMap;
use std::path::{Path, PathBuf};

use serde::Deserialize;

use crate::contracts::LanguageCode;
use crate::error::WorkerError;

pub const DEFAULT_WORKER_CONCURRENCY: usize = 1;
pub const DEFAULT_ISOLATE_BOX_ID_OFFSET: u32 = 0;
pub const DEFAULT_MAX_BUNDLE_CACHE_MB: u64 = 2048;
pub const DEFAULT_GRACEFUL_SHUTDOWN_TIMEOUT_SECS: u64 = 30;
pub const DEFAULT_REDIS_URL: &str = "redis://oj_worker:dev_worker_pass@127.0.0.1:6380/0";
pub const DEFAULT_LMS_BASE_URL: &str = "http://127.0.0.1:8000";
pub const DEFAULT_PCH_DIR: &str = "/opt/reejudge/pch";
pub const DEFAULT_BUNDLE_CACHE_DIR: &str = "/var/cache/reejudge/bundles";
pub const DEFAULT_LANGUAGES_CONFIG_PATH: &str = "languages.toml";
pub const DEFAULT_WORKER_ID: &str = "worker-local-0";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SandboxMode {
    Isolate,
    Fake,
}

impl SandboxMode {
    fn parse(raw: &str) -> Result<Self, WorkerError> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "isolate" => Ok(Self::Isolate),
            "fake" => Ok(Self::Fake),
            other => Err(WorkerError::Config(format!(
                "invalid SANDBOX_MODE '{other}'; expected 'isolate' or 'fake'"
            ))),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WorkerConfig {
    pub worker_id: String,
    pub worker_concurrency: usize,
    pub sandbox_mode: SandboxMode,
    pub isolate_box_id_offset: u32,
    pub max_bundle_cache_mb: u64,
    pub graceful_shutdown_timeout_secs: u64,
    pub redis_url: String,
    pub lms_base_url: String,
    pub worker_api_key: String,
    pub worker_hmac_secret: String,
    pub pch_dir: PathBuf,
    pub bundle_cache_dir: PathBuf,
    pub languages_config_path: PathBuf,
}

impl WorkerConfig {
    pub fn from_env() -> Result<Self, WorkerError> {
        Self::from_lookup(|key| std::env::var(key).ok())
    }

    pub fn from_lookup<F>(lookup: F) -> Result<Self, WorkerError>
    where
        F: Fn(&str) -> Option<String>,
    {
        let worker_concurrency = parse_or_default(
            lookup("WORKER_CONCURRENCY"),
            DEFAULT_WORKER_CONCURRENCY,
            "WORKER_CONCURRENCY",
        )?;
        if worker_concurrency == 0 {
            return Err(WorkerError::Config(
                "WORKER_CONCURRENCY must be at least 1".to_string(),
            ));
        }

        let sandbox_mode = match lookup("SANDBOX_MODE") {
            Some(raw) if !raw.trim().is_empty() => SandboxMode::parse(&raw)?,
            _ => SandboxMode::Isolate,
        };

        let isolate_box_id_offset = parse_or_default(
            lookup("ISOLATE_BOX_ID_OFFSET"),
            DEFAULT_ISOLATE_BOX_ID_OFFSET,
            "ISOLATE_BOX_ID_OFFSET",
        )?;
        let max_bundle_cache_mb = parse_or_default(
            lookup("MAX_BUNDLE_CACHE_MB"),
            DEFAULT_MAX_BUNDLE_CACHE_MB,
            "MAX_BUNDLE_CACHE_MB",
        )?;
        let graceful_shutdown_timeout_secs = parse_or_default(
            lookup("GRACEFUL_SHUTDOWN_TIMEOUT_SECS"),
            DEFAULT_GRACEFUL_SHUTDOWN_TIMEOUT_SECS,
            "GRACEFUL_SHUTDOWN_TIMEOUT_SECS",
        )?;

        Ok(Self {
            worker_id: non_empty_or(lookup("WORKER_ID"), DEFAULT_WORKER_ID),
            worker_concurrency,
            sandbox_mode,
            isolate_box_id_offset,
            max_bundle_cache_mb,
            graceful_shutdown_timeout_secs,
            redis_url: non_empty_or(lookup("REDIS_URL"), DEFAULT_REDIS_URL),
            lms_base_url: non_empty_or(lookup("LMS_BASE_URL"), DEFAULT_LMS_BASE_URL)
                .trim_end_matches('/')
                .to_string(),
            worker_api_key: lookup("WORKER_API_KEY").unwrap_or_default(),
            worker_hmac_secret: lookup("WORKER_HMAC_SECRET").unwrap_or_default(),
            pch_dir: PathBuf::from(non_empty_or(lookup("PCH_DIR"), DEFAULT_PCH_DIR)),
            bundle_cache_dir: PathBuf::from(non_empty_or(
                lookup("BUNDLE_CACHE_DIR"),
                DEFAULT_BUNDLE_CACHE_DIR,
            )),
            languages_config_path: PathBuf::from(non_empty_or(
                lookup("LANGUAGES_CONFIG_PATH"),
                DEFAULT_LANGUAGES_CONFIG_PATH,
            )),
        })
    }
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
pub struct LanguageProfile {
    pub source_filename: String,
    pub executable_filename: String,
    pub compiler: String,
    pub compile_args: Vec<String>,
    #[serde(default)]
    pub pch_flags: Vec<String>,
    #[serde(default)]
    pub pch_header: Option<String>,
    pub run_command: Vec<String>,
    pub max_processes: u32,
    pub compile_processes: u32,
    #[serde(default)]
    pub pch_enabled: bool,
    #[serde(default)]
    pub compile_env: HashMap<String, String>,
    #[serde(default)]
    pub run_env: HashMap<String, String>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
pub struct LanguagesConfig {
    pub languages: HashMap<LanguageCode, LanguageProfile>,
}

impl LanguagesConfig {
    pub fn from_toml_str(raw: &str) -> Result<Self, WorkerError> {
        let parsed: Self = toml::from_str(raw)?;
        for required in [
            LanguageCode::C,
            LanguageCode::Cpp20,
            LanguageCode::Py312,
            LanguageCode::Java21,
            LanguageCode::Node22,
            LanguageCode::Go124,
            LanguageCode::Rust,
        ] {
            if !parsed.languages.contains_key(&required) {
                return Err(WorkerError::Config(format!(
                    "missing required language profile '{required:?}' in languages.toml"
                )));
            }
        }
        Ok(parsed)
    }

    pub fn from_path(path: &Path) -> Result<Self, WorkerError> {
        let raw = std::fs::read_to_string(path)?;
        Self::from_toml_str(&raw)
    }

    pub fn profile(&self, code: LanguageCode) -> Result<&LanguageProfile, WorkerError> {
        self.languages
            .get(&code)
            .ok_or_else(|| WorkerError::Config(format!("unsupported language code: {code:?}")))
    }
}

fn non_empty_or(value: Option<String>, default: &str) -> String {
    match value {
        Some(v) if !v.trim().is_empty() => v,
        _ => default.to_string(),
    }
}

fn parse_or_default<T>(value: Option<String>, default: T, name: &str) -> Result<T, WorkerError>
where
    T: std::str::FromStr,
    T::Err: std::fmt::Display,
{
    match value {
        Some(raw) if !raw.trim().is_empty() => raw
            .trim()
            .parse::<T>()
            .map_err(|err| WorkerError::Config(format!("invalid {name} '{raw}': {err}"))),
        _ => Ok(default),
    }
}
