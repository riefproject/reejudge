use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command as StdCommand, Stdio};

use tokio::process::Command;
use uuid::Uuid;

use crate::error::WorkerError;
use crate::sandbox::{
    interactive_pipe::PipedProcess, map_meta_to_execution_result, map_meta_to_verdict,
    parse_isolate_meta, read_optional_box_file, truncate_utf8_bytes, BoxFuture, Sandbox,
    SandboxFactory, SandboxRunOutput, SandboxRunSpec, DEFAULT_OUTPUT_TRUNCATE_BYTES,
    EXTRA_TIME_GRACE_SECS,
};

pub const DEFAULT_ISOLATE_BIN: &str = "isolate";

#[derive(Debug, Clone)]
pub struct IsolateSandboxFactory {
    isolate_bin: PathBuf,
    box_id_offset: u32,
}

impl IsolateSandboxFactory {
    pub fn new(box_id_offset: u32) -> Self {
        Self {
            isolate_bin: PathBuf::from(DEFAULT_ISOLATE_BIN),
            box_id_offset,
        }
    }

    pub fn with_binary(isolate_bin: PathBuf, box_id_offset: u32) -> Self {
        Self {
            isolate_bin,
            box_id_offset,
        }
    }
}

impl SandboxFactory for IsolateSandboxFactory {
    fn create_box(&self, slot_index: u32) -> Result<Box<dyn Sandbox>, WorkerError> {
        let box_id = self.box_id_offset.saturating_add(slot_index);
        let sandbox = IsolateSandbox::init(&self.isolate_bin, box_id)?;
        Ok(Box::new(sandbox))
    }
}

#[derive(Debug)]
pub struct IsolateSandbox {
    isolate_bin: PathBuf,
    box_id: u32,
    work_dir: PathBuf,
}

impl IsolateSandbox {
    pub fn init(isolate_bin: &Path, box_id: u32) -> Result<Self, WorkerError> {
        let output = run_isolate_init(isolate_bin, box_id)?;
        let init_out = if output.status.success() {
            output
        } else {
            let stderr = String::from_utf8_lossy(&output.stderr);
            if stderr.contains("Box already exists") {
                let _ = run_isolate_cleanup(isolate_bin, box_id);
                let retry = run_isolate_init(isolate_bin, box_id)?;
                if !retry.status.success() {
                    let retry_err = String::from_utf8_lossy(&retry.stderr);
                    return Err(WorkerError::Sandbox(format!(
                        "isolate --init retry failed for box {box_id}: {retry_err}"
                    )));
                }
                retry
            } else {
                return Err(WorkerError::Sandbox(format!(
                    "isolate --init failed for box {box_id}: {stderr}"
                )));
            }
        };

        let root = String::from_utf8_lossy(&init_out.stdout).trim().to_string();
        if root.is_empty() {
            return Err(WorkerError::Sandbox(format!(
                "isolate --init returned empty root path for box {box_id}"
            )));
        }

        Ok(Self {
            isolate_bin: isolate_bin.to_path_buf(),
            box_id,
            work_dir: PathBuf::from(root).join("box"),
        })
    }

    async fn run_inner(&self, spec: &SandboxRunSpec) -> Result<SandboxRunOutput, WorkerError> {
        if spec.command.is_empty() {
            return Err(WorkerError::InvalidInput(
                "sandbox command must not be empty".to_string(),
            ));
        }

        let meta_path = std::env::temp_dir().join(format!(
            "reejudge-meta-{}-{}.txt",
            self.box_id,
            Uuid::new_v4()
        ));
        let args = build_isolate_run_args(self.box_id, &meta_path, spec);

        let output = Command::new(&self.isolate_bin)
            .args(&args)
            .output()
            .await
            .map_err(|err| WorkerError::Sandbox(format!("failed to invoke isolate: {err}")))?;

        let meta_raw = fs::read_to_string(&meta_path).map_err(|err| {
            let stderr = String::from_utf8_lossy(&output.stderr);
            WorkerError::Sandbox(format!(
                "missing isolate meta file ({err}); isolate stderr: {stderr}"
            ))
        })?;
        let _ = fs::remove_file(&meta_path);

        let meta = parse_isolate_meta(&meta_raw)?;
        let execution = map_meta_to_execution_result(&meta, spec.memory_limit_kb);
        let verdict_override = map_meta_to_verdict(&meta, spec.memory_limit_kb);

        let stdout_bytes = read_optional_box_file(&self.work_dir, spec.stdout_file.as_deref())?;
        let stderr_bytes = read_optional_box_file(&self.work_dir, spec.stderr_file.as_deref())?;

        Ok(SandboxRunOutput {
            execution,
            meta,
            verdict_override,
            stdout_truncated: truncate_utf8_bytes(&stdout_bytes, DEFAULT_OUTPUT_TRUNCATE_BYTES),
            stderr_truncated: truncate_utf8_bytes(&stderr_bytes, DEFAULT_OUTPUT_TRUNCATE_BYTES),
        })
    }
}

impl Drop for IsolateSandbox {
    fn drop(&mut self) {
        let _ = run_isolate_cleanup(&self.isolate_bin, self.box_id);
    }
}

impl Sandbox for IsolateSandbox {
    fn box_id(&self) -> u32 {
        self.box_id
    }

    fn work_dir(&self) -> &Path {
        &self.work_dir
    }

    fn run<'a>(
        &'a self,
        spec: &'a SandboxRunSpec,
    ) -> BoxFuture<'a, Result<SandboxRunOutput, WorkerError>> {
        Box::pin(async move { self.run_inner(spec).await })
    }

    fn spawn_piped(&self, spec: &SandboxRunSpec) -> Result<PipedProcess, WorkerError> {
        if spec.command.is_empty() {
            return Err(WorkerError::InvalidInput(
                "sandbox command must not be empty".to_string(),
            ));
        }
        let meta_path = std::env::temp_dir().join(format!(
            "reejudge-meta-{}-{}.txt",
            self.box_id,
            Uuid::new_v4()
        ));
        let args = build_isolate_run_args(self.box_id, &meta_path, spec);
        let child = Command::new(&self.isolate_bin)
            .args(&args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|err| WorkerError::Sandbox(format!("failed to spawn isolate: {err}")))?;
        Ok(PipedProcess {
            child,
            work_dir: self.work_dir.clone(),
            meta_path: Some(meta_path),
            time_limit_ms: spec.time_limit_ms,
            wall_time_limit_ms: spec.wall_time_limit_ms,
            memory_limit_kb: spec.memory_limit_kb,
            stderr_file: spec.stderr_file.clone(),
        })
    }
}

pub fn build_isolate_run_args(box_id: u32, meta_path: &Path, spec: &SandboxRunSpec) -> Vec<String> {
    let time_secs = format!("{:.3}", (spec.time_limit_ms as f64) / 1000.0);
    let wall_secs = format!("{:.3}", (spec.wall_time_limit_ms as f64) / 1000.0);

    let mut args = vec![
        "--cg".to_string(),
        format!("--box-id={box_id}"),
        format!("--cg-mem={}", spec.memory_limit_kb),
        format!("-k{}", spec.stack_limit_kb),
        format!("--time={time_secs}"),
        format!("--wall-time={wall_secs}"),
        format!("--processes={}", spec.max_processes),
        format!("--fsize={}", spec.max_file_size_kb),
        format!("--meta={}", meta_path.display()),
        "--env=PATH=/usr/local/bin:/usr/bin:/bin".to_string(),
    ];

    if spec.enable_extra_time {
        args.push(format!("-x{EXTRA_TIME_GRACE_SECS}"));
    }

    if let Some(stdin) = &spec.stdin_file {
        args.push(format!("--stdin={stdin}"));
    }
    if let Some(stdout) = &spec.stdout_file {
        args.push(format!("--stdout={stdout}"));
    }
    if let Some(stderr) = &spec.stderr_file {
        args.push(format!("--stderr={stderr}"));
    }

    for mount in &spec.mounts {
        let host = mount.host_path.display();
        if mount.read_only {
            args.push(format!("--dir={}={host}", mount.sandbox_path));
        } else {
            args.push(format!("--dir={}={host}:rw", mount.sandbox_path));
        }
    }

    for (k, v) in &spec.env {
        args.push(format!("--env={k}={v}"));
    }

    args.push("--run".to_string());
    args.push("--".to_string());
    args.extend(spec.command.iter().cloned());
    args
}

fn run_isolate_init(isolate_bin: &Path, box_id: u32) -> Result<std::process::Output, WorkerError> {
    StdCommand::new(isolate_bin)
        .args(["--cg", &format!("--box-id={box_id}"), "--init"])
        .output()
        .map_err(|err| WorkerError::Sandbox(format!("failed to invoke isolate --init: {err}")))
}

fn run_isolate_cleanup(
    isolate_bin: &Path,
    box_id: u32,
) -> Result<std::process::Output, WorkerError> {
    StdCommand::new(isolate_bin)
        .args(["--cg", &format!("--box-id={box_id}"), "--cleanup"])
        .output()
        .map_err(|err| WorkerError::Sandbox(format!("failed to invoke isolate --cleanup: {err}")))
}
