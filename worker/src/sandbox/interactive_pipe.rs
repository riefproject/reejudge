use std::fs;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use tokio::process::Child;

use crate::error::WorkerError;
use crate::sandbox::{
    map_meta_to_execution_result, map_meta_to_verdict, parse_isolate_meta, read_optional_box_file,
    truncate_utf8_bytes, Sandbox, SandboxMeta, SandboxRunOutput, SandboxRunSpec,
    DEFAULT_OUTPUT_TRUNCATE_BYTES,
};

pub struct PipedProcess {
    pub child: Child,
    pub work_dir: PathBuf,
    pub meta_path: Option<PathBuf>,
    pub time_limit_ms: u64,
    pub wall_time_limit_ms: u64,
    pub memory_limit_kb: u64,
    pub stderr_file: Option<String>,
}

pub async fn run_interactive_pair(
    contestant: &dyn Sandbox,
    contestant_spec: &SandboxRunSpec,
    communicator: &dyn Sandbox,
    communicator_spec: &SandboxRunSpec,
) -> Result<(SandboxRunOutput, SandboxRunOutput), WorkerError> {
    let mut c_proc = contestant.spawn_piped(contestant_spec)?;
    let mut comm_proc = communicator.spawn_piped(communicator_spec)?;

    let mut c_stdout = c_proc
        .child
        .stdout
        .take()
        .ok_or_else(|| WorkerError::Sandbox("missing piped contestant stdout".into()))?;
    let mut c_stdin = c_proc
        .child
        .stdin
        .take()
        .ok_or_else(|| WorkerError::Sandbox("missing piped contestant stdin".into()))?;
    let mut comm_stdout = comm_proc
        .child
        .stdout
        .take()
        .ok_or_else(|| WorkerError::Sandbox("missing piped communicator stdout".into()))?;
    let mut comm_stdin = comm_proc
        .child
        .stdin
        .take()
        .ok_or_else(|| WorkerError::Sandbox("missing piped communicator stdin".into()))?;

    let c_to_comm = tokio::spawn(async move {
        let _ = tokio::io::copy(&mut c_stdout, &mut comm_stdin).await;
        drop(comm_stdin);
    });
    let comm_to_c = tokio::spawn(async move {
        let _ = tokio::io::copy(&mut comm_stdout, &mut c_stdin).await;
        drop(c_stdin);
    });

    let (c_res, comm_res) = tokio::join!(wait_piped_process(c_proc), wait_piped_process(comm_proc));
    let _ = c_to_comm.await;
    let _ = comm_to_c.await;
    Ok((c_res?, comm_res?))
}

async fn wait_piped_process(mut proc: PipedProcess) -> Result<SandboxRunOutput, WorkerError> {
    let meta = if let Some(meta_path) = proc.meta_path {
        let guard_ms = proc.wall_time_limit_ms.max(1).saturating_add(3_000);
        let timed = tokio::time::timeout(Duration::from_millis(guard_ms), proc.child.wait()).await;
        if timed.is_err() {
            let _ = proc.child.kill().await;
            let _ = proc.child.wait().await;
        }
        let meta_raw = fs::read_to_string(&meta_path).map_err(|err| {
            WorkerError::Sandbox(format!("missing isolate meta file in piped run: {err}"))
        })?;
        let _ = fs::remove_file(&meta_path);
        parse_isolate_meta(&meta_raw)?
    } else {
        wait_child_with_timeout(&mut proc.child, proc.time_limit_ms.max(1)).await?
    };

    let execution = map_meta_to_execution_result(&meta, proc.memory_limit_kb);
    let verdict_override = map_meta_to_verdict(&meta, proc.memory_limit_kb);
    let stderr_bytes = read_optional_box_file(&proc.work_dir, proc.stderr_file.as_deref())?;

    Ok(SandboxRunOutput {
        execution,
        meta,
        verdict_override,
        stdout_truncated: String::new(),
        stderr_truncated: truncate_utf8_bytes(&stderr_bytes, DEFAULT_OUTPUT_TRUNCATE_BYTES),
    })
}

pub(crate) async fn wait_child_with_timeout(
    child: &mut Child,
    timeout_ms: u64,
) -> Result<SandboxMeta, WorkerError> {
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
