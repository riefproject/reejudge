use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::{Duration, Instant};

use tokio::process::{Child, Command};
use uuid::Uuid;

use crate::error::WorkerError;
use crate::sandbox::{
    map_meta_to_execution_result, map_meta_to_verdict, read_optional_box_file, truncate_utf8_bytes,
    validate_relative_name, BoxFuture, Sandbox, SandboxFactory, SandboxMeta, SandboxRunOutput,
    SandboxRunSpec, DEFAULT_OUTPUT_TRUNCATE_BYTES,
};

#[derive(Debug, Clone)]
pub struct FakeSandboxFactory {
    base_dir: PathBuf,
    box_id_offset: u32,
}

impl FakeSandboxFactory {
    pub fn new(base_dir: PathBuf, box_id_offset: u32) -> Self {
        Self {
            base_dir,
            box_id_offset,
        }
    }

    pub fn system_temp(box_id_offset: u32) -> Self {
        Self::new(
            std::env::temp_dir().join("reejudge-fake-sandbox"),
            box_id_offset,
        )
    }
}

impl SandboxFactory for FakeSandboxFactory {
    fn create_box(&self, slot_index: u32) -> Result<Box<dyn Sandbox>, WorkerError> {
        let box_id = self.box_id_offset.saturating_add(slot_index);
        let dir = self
            .base_dir
            .join(format!("box-{box_id}-{}", Uuid::new_v4()));
        fs::create_dir_all(&dir)?;
        Ok(Box::new(FakeSandbox {
            box_id,
            work_dir: dir,
        }))
    }
}

#[derive(Debug)]
pub struct FakeSandbox {
    box_id: u32,
    work_dir: PathBuf,
}

impl Drop for FakeSandbox {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.work_dir);
    }
}

impl Sandbox for FakeSandbox {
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
}

impl FakeSandbox {
    async fn run_inner(&self, spec: &SandboxRunSpec) -> Result<SandboxRunOutput, WorkerError> {
        let Some((program, args)) = spec.command.split_first() else {
            return Err(WorkerError::InvalidInput(
                "sandbox command must not be empty".to_string(),
            ));
        };

        let mut cmd = Command::new(program);
        cmd.args(args).current_dir(&self.work_dir);
        for (k, v) in &spec.env {
            cmd.env(k, v);
        }
        self.configure_stdio(&mut cmd, spec)?;

        let mut child = cmd.spawn().map_err(|err| {
            WorkerError::Sandbox(format!("failed to spawn command '{program}': {err}"))
        })?;
        let meta = wait_with_timeout(&mut child, spec.time_limit_ms.max(1)).await?;

        let stdout_bytes = read_optional_box_file(&self.work_dir, spec.stdout_file.as_deref())?;
        let stderr_bytes = read_optional_box_file(&self.work_dir, spec.stderr_file.as_deref())?;

        let execution = map_meta_to_execution_result(&meta, spec.memory_limit_kb);
        let verdict_override = map_meta_to_verdict(&meta, spec.memory_limit_kb);

        Ok(SandboxRunOutput {
            execution,
            meta,
            verdict_override,
            stdout_truncated: truncate_utf8_bytes(&stdout_bytes, DEFAULT_OUTPUT_TRUNCATE_BYTES),
            stderr_truncated: truncate_utf8_bytes(&stderr_bytes, DEFAULT_OUTPUT_TRUNCATE_BYTES),
        })
    }

    fn configure_stdio(&self, cmd: &mut Command, spec: &SandboxRunSpec) -> Result<(), WorkerError> {
        if let Some(stdin_rel) = &spec.stdin_file {
            let stdin_path = self.work_dir.join(validate_relative_name(stdin_rel)?);
            cmd.stdin(Stdio::from(File::open(stdin_path)?));
        } else {
            cmd.stdin(Stdio::null());
        }

        if let Some(stdout_rel) = &spec.stdout_file {
            let stdout_path = self.work_dir.join(validate_relative_name(stdout_rel)?);
            cmd.stdout(Stdio::from(File::create(stdout_path)?));
        } else {
            cmd.stdout(Stdio::piped());
        }

        if let Some(stderr_rel) = &spec.stderr_file {
            let stderr_path = self.work_dir.join(validate_relative_name(stderr_rel)?);
            cmd.stderr(Stdio::from(File::create(stderr_path)?));
        } else {
            cmd.stderr(Stdio::piped());
        }

        Ok(())
    }
}

async fn wait_with_timeout(child: &mut Child, timeout_ms: u64) -> Result<SandboxMeta, WorkerError> {
    let started = Instant::now();
    let timed = tokio::time::timeout(Duration::from_millis(timeout_ms), child.wait()).await;
    let elapsed_ms = started.elapsed().as_millis() as u64;

    let mut meta = SandboxMeta {
        time_ms: elapsed_ms,
        wall_time_ms: elapsed_ms,
        ..SandboxMeta::default()
    };

    match timed {
        Ok(Ok(exit_status)) => {
            if let Some(code) = exit_status.code() {
                meta.exit_code = Some(code);
                if code != 0 {
                    meta.status = Some("RE".to_string());
                }
            } else {
                meta.status = Some("SG".to_string());
                meta.killed = true;
                #[cfg(unix)]
                {
                    use std::os::unix::process::ExitStatusExt;
                    meta.exit_signal = exit_status.signal();
                }
            }
        }
        Ok(Err(err)) => {
            return Err(WorkerError::Sandbox(format!(
                "failed waiting on sandboxed process: {err}"
            )));
        }
        Err(_) => {
            let _ = child.kill().await;
            let _ = child.wait().await;
            meta.status = Some("TO".to_string());
            meta.killed = true;
            meta.time_ms = timeout_ms;
        }
    }

    Ok(meta)
}
