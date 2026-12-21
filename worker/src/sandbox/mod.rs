pub mod fake;
pub mod interactive_pipe;
pub mod isolate;

use std::fs;
use std::future::Future;
use std::path::{Path, PathBuf};
use std::pin::Pin;

use crate::contracts::{ExecutionResult, ExecutionStatus, Verdict};
use crate::error::WorkerError;

pub const DEFAULT_OUTPUT_TRUNCATE_BYTES: usize = 32 * 1024;
pub const EXTRA_TIME_GRACE_SECS: &str = "0.5";

pub type BoxFuture<'a, T> = Pin<Box<dyn Future<Output = T> + Send + 'a>>;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SandboxMount {
    pub host_path: PathBuf,
    pub sandbox_path: String,
    pub read_only: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SandboxRunSpec {
    pub command: Vec<String>,
    pub stdin_file: Option<String>,
    pub stdout_file: Option<String>,
    pub stderr_file: Option<String>,
    pub time_limit_ms: u64,
    pub wall_time_limit_ms: u64,
    pub memory_limit_kb: u64,
    pub stack_limit_kb: u64,
    pub max_processes: u32,
    pub max_file_size_kb: u64,
    pub mounts: Vec<SandboxMount>,
    pub env: Vec<(String, String)>,
    pub enable_extra_time: bool,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct SandboxMeta {
    pub time_ms: u64,
    pub wall_time_ms: u64,
    pub cg_mem_kb: Option<u64>,
    pub max_rss_kb: Option<u64>,
    pub exit_code: Option<i32>,
    pub exit_signal: Option<i32>,
    pub killed: bool,
    pub status: Option<String>,
    pub message: Option<String>,
    pub cg_oom_killed: bool,
}

impl SandboxMeta {
    pub fn effective_memory_kb(&self) -> u64 {
        self.cg_mem_kb.or(self.max_rss_kb).unwrap_or(0)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SandboxRunOutput {
    pub execution: ExecutionResult,
    pub meta: SandboxMeta,
    pub verdict_override: Option<Verdict>,
    pub stdout_truncated: String,
    pub stderr_truncated: String,
}

pub trait Sandbox: Send + Sync {
    fn box_id(&self) -> u32;
    fn work_dir(&self) -> &Path;

    fn write_file(&self, rel_name: &str, content: &[u8]) -> Result<PathBuf, WorkerError> {
        let rel = validate_relative_name(rel_name)?;
        let full = self.work_dir().join(rel);
        if let Some(parent) = full.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(&full, content)?;
        Ok(full)
    }

    fn read_file(&self, rel_name: &str) -> Result<Vec<u8>, WorkerError> {
        let rel = validate_relative_name(rel_name)?;
        Ok(fs::read(self.work_dir().join(rel))?)
    }

    fn set_executable_readonly(&self, rel_name: &str) -> Result<(), WorkerError> {
        let rel = validate_relative_name(rel_name)?;
        let full = self.work_dir().join(rel);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mut perms = fs::metadata(&full)?.permissions();
            perms.set_mode(0o555);
            fs::set_permissions(&full, perms)?;
        }
        Ok(())
    }

    fn remove_all_files_except(&self, keep: &[&str]) -> Result<(), WorkerError> {
        remove_files_except_in_dir(self.work_dir(), keep)
    }

    fn run<'a>(
        &'a self,
        spec: &'a SandboxRunSpec,
    ) -> BoxFuture<'a, Result<SandboxRunOutput, WorkerError>>;

    fn spawn_piped(
        &self,
        spec: &SandboxRunSpec,
    ) -> Result<interactive_pipe::PipedProcess, WorkerError>;
}

pub trait SandboxFactory: Send + Sync {
    fn create_box(&self, slot_index: u32) -> Result<Box<dyn Sandbox>, WorkerError>;
}

pub fn truncate_utf8_bytes(bytes: &[u8], max_bytes: usize) -> String {
    if bytes.len() <= max_bytes {
        return String::from_utf8_lossy(bytes).into_owned();
    }
    let slice = &bytes[..max_bytes];
    let lossy = String::from_utf8_lossy(slice);
    let mut owned = lossy.into_owned();
    while owned.len() > max_bytes {
        owned.pop();
    }
    owned
}

pub fn parse_isolate_meta(meta_str: &str) -> Result<SandboxMeta, WorkerError> {
    let mut meta = SandboxMeta::default();

    for raw_line in meta_str.lines() {
        let line = raw_line.trim();
        if line.is_empty() {
            continue;
        }
        let Some((key, val)) = line.split_once(':') else {
            return Err(WorkerError::Sandbox(format!(
                "malformed isolate meta line: '{line}'"
            )));
        };
        match key {
            "time" => meta.time_ms = parse_seconds_to_ms(val, "time")?,
            "time-wall" => meta.wall_time_ms = parse_seconds_to_ms(val, "time-wall")?,
            "cg-mem" => meta.cg_mem_kb = Some(parse_u64(val, "cg-mem")?),
            "max-rss" => meta.max_rss_kb = Some(parse_u64(val, "max-rss")?),
            "exitcode" => meta.exit_code = Some(parse_i32(val, "exitcode")?),
            "exitsig" => meta.exit_signal = Some(parse_i32(val, "exitsig")?),
            "killed" => meta.killed = val == "1" || val.eq_ignore_ascii_case("true"),
            "cg-oom-killed" => meta.cg_oom_killed = val == "1" || val.eq_ignore_ascii_case("true"),
            "status" => meta.status = Some(val.to_string()),
            "message" => meta.message = Some(val.to_string()),
            _ => {}
        }
    }

    Ok(meta)
}

pub fn map_meta_to_verdict(meta: &SandboxMeta, memory_limit_kb: u64) -> Option<Verdict> {
    let mem_exceeded =
        meta.cg_oom_killed || (memory_limit_kb > 0 && meta.effective_memory_kb() > memory_limit_kb);

    match meta.status.as_deref() {
        Some("XX") => Some(Verdict::Se),
        Some("TO") => Some(Verdict::Tle),
        Some("SG") | Some("RE") => {
            if mem_exceeded || message_indicates_oom(meta.message.as_deref()) {
                Some(Verdict::Mle)
            } else {
                Some(Verdict::Rte)
            }
        }
        Some(_) => Some(Verdict::Se),
        None => {
            if mem_exceeded {
                Some(Verdict::Mle)
            } else if meta.exit_code.unwrap_or(0) != 0 {
                Some(Verdict::Rte)
            } else {
                None
            }
        }
    }
}

pub fn map_meta_to_execution_result(meta: &SandboxMeta, memory_limit_kb: u64) -> ExecutionResult {
    let mem_kb = meta.effective_memory_kb();
    let mem_exceeded = meta.cg_oom_killed || (memory_limit_kb > 0 && mem_kb > memory_limit_kb);

    let status = match meta.status.as_deref() {
        Some("XX") => ExecutionStatus::InternalError,
        Some("TO") => ExecutionStatus::TimedOut,
        Some("SG") => {
            if mem_exceeded || message_indicates_oom(meta.message.as_deref()) {
                ExecutionStatus::MemoryLimitExceeded
            } else {
                ExecutionStatus::KilledOnSignal
            }
        }
        Some("RE") => {
            if mem_exceeded || message_indicates_oom(meta.message.as_deref()) {
                ExecutionStatus::MemoryLimitExceeded
            } else {
                ExecutionStatus::NonzeroExitCode
            }
        }
        Some(_) => ExecutionStatus::InternalError,
        None => {
            if mem_exceeded {
                ExecutionStatus::MemoryLimitExceeded
            } else if meta.exit_code.unwrap_or(0) != 0 {
                ExecutionStatus::NonzeroExitCode
            } else {
                ExecutionStatus::ZeroExitCode
            }
        }
    };

    ExecutionResult {
        status,
        time_ms: meta.time_ms,
        wall_time_ms: meta.wall_time_ms,
        memory_kb: mem_kb,
        exit_signal: meta.exit_signal,
        is_killed: meta.killed || meta.cg_oom_killed,
    }
}

pub(crate) fn validate_relative_name(rel_name: &str) -> Result<&Path, WorkerError> {
    let path = Path::new(rel_name);
    if rel_name.is_empty()
        || path.is_absolute()
        || path
            .components()
            .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err(WorkerError::InvalidInput(format!(
            "unsafe sandbox filename: '{rel_name}'"
        )));
    }
    Ok(path)
}

pub(crate) fn read_optional_box_file(
    work_dir: &Path,
    rel_file: Option<&str>,
) -> Result<Vec<u8>, WorkerError> {
    match rel_file {
        Some(rel) => {
            let path = work_dir.join(validate_relative_name(rel)?);
            if path.exists() {
                Ok(fs::read(path)?)
            } else {
                Ok(Vec::new())
            }
        }
        None => Ok(Vec::new()),
    }
}

pub(crate) fn remove_files_except_in_dir(dir: &Path, keep: &[&str]) -> Result<(), WorkerError> {
    for entry in std::fs::read_dir(dir)? {
        let entry = entry?;
        let file_name = entry.file_name();
        let name_str = file_name.to_string_lossy();
        if keep.iter().any(|kept| *kept == name_str.as_ref()) {
            continue;
        }
        let path = entry.path();
        if path.is_dir() {
            std::fs::remove_dir_all(&path)?;
        } else {
            std::fs::remove_file(&path)?;
        }
    }
    Ok(())
}

fn message_indicates_oom(msg: Option<&str>) -> bool {
    msg.is_some_and(|m| {
        let lower = m.to_ascii_lowercase();
        lower.contains("oom") || lower.contains("out of memory")
    })
}

fn parse_seconds_to_ms(raw: &str, field: &str) -> Result<u64, WorkerError> {
    let secs = raw
        .trim()
        .parse::<f64>()
        .map_err(|err| WorkerError::Sandbox(format!("invalid isolate meta '{field}': {err}")))?;
    if !secs.is_finite() || secs < 0.0 {
        return Err(WorkerError::Sandbox(format!(
            "negative or non-finite isolate meta '{field}'"
        )));
    }
    Ok((secs * 1000.0).round() as u64)
}

fn parse_u64(raw: &str, field: &str) -> Result<u64, WorkerError> {
    raw.trim()
        .parse::<u64>()
        .map_err(|err| WorkerError::Sandbox(format!("invalid isolate meta '{field}': {err}")))
}

fn parse_i32(raw: &str, field: &str) -> Result<i32, WorkerError> {
    raw.trim()
        .parse::<i32>()
        .map_err(|err| WorkerError::Sandbox(format!("invalid isolate meta '{field}': {err}")))
}
