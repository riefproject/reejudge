use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::{Duration, Instant};

use tokio::process::Command;
use uuid::Uuid;

use crate::error::WorkerError;
use crate::sandbox::{
    map_meta_to_execution_result, map_meta_to_verdict, remove_files_except_in_dir,
    truncate_utf8_bytes, validate_relative_name, BoxFuture, Sandbox, SandboxFactory, SandboxMeta,
    SandboxRunOutput, SandboxRunSpec, DEFAULT_OUTPUT_TRUNCATE_BYTES,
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

    fn write_file(&self, rel_name: &str, content: &[u8]) -> Result<PathBuf, WorkerError> {
        let rel = validate_relative_name(rel_name)?;
        let full = self.work_dir.join(rel);
        if let Some(parent) = full.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(&full, content)?;
        Ok(full)
    }

    fn read_file(&self, rel_name: &str) -> Result<Vec<u8>, WorkerError> {
        let rel = validate_relative_name(rel_name)?;
        Ok(fs::read(self.work_dir.join(rel))?)
    }

    fn set_executable_readonly(&self, rel_name: &str) -> Result<(), WorkerError> {
        let rel = validate_relative_name(rel_name)?;
        let full = self.work_dir.join(rel);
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
        remove_files_except_in_dir(&self.work_dir, keep)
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

        if let Some(stdin_rel) = &spec.stdin_file {
            let stdin_path = self.work_dir.join(validate_relative_name(stdin_rel)?);
            let file = File::open(stdin_path)?;
            cmd.stdin(Stdio::from(file));
        } else {
            cmd.stdin(Stdio::null());
        }

        let stdout_path = match &spec.stdout_file {
            Some(rel) => {
                let p = self.work_dir.join(validate_relative_name(rel)?);
                let file = File::create(&p)?;
                cmd.stdout(Stdio::from(file));
                Some(p)
            }
            None => {
                cmd.stdout(Stdio::piped());
                None
            }
        };

        let stderr_path = match &spec.stderr_file {
            Some(rel) => {
                let p = self.work_dir.join(validate_relative_name(rel)?);
                let file = File::create(&p)?;
                cmd.stderr(Stdio::from(file));
                Some(p)
            }
            None => {
                cmd.stderr(Stdio::piped());
                None
            }
        };

        let started = Instant::now();
        let mut child = cmd.spawn().map_err(|err| {
            WorkerError::Sandbox(format!("failed to spawn command '{program}': {err}"))
        })?;

        let timeout_ms = spec.time_limit_ms.max(1);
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

        let stdout_bytes = read_optional_bytes(stdout_path.as_deref())?;
        let stderr_bytes = read_optional_bytes(stderr_path.as_deref())?;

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
}

fn read_optional_bytes(path: Option<&Path>) -> Result<Vec<u8>, WorkerError> {
    match path {
        Some(p) if p.exists() => Ok(fs::read(p)?),
        _ => Ok(Vec::new()),
    }
}
