use std::sync::Arc;
use std::time::Instant;

use crate::config::{LanguageProfile, LanguagesConfig};
use crate::contracts::{CustomRunResult, JobLimits, LanguageCode, Verdict};
use crate::engine::compiler::{expand_run_command, sorted_env_pairs, SolutionCompiler};
use crate::error::WorkerError;
use crate::sandbox::{SandboxFactory, SandboxRunSpec};

pub const EXECUTE_FSIZE_KB: u64 = 32_768;
pub const STDIN_FILENAME: &str = "in.txt";
pub const STDOUT_FILENAME: &str = "out.txt";
pub const STDERR_FILENAME: &str = "err.txt";

#[derive(Debug, Clone)]
pub struct CustomRunRequest {
    pub language: LanguageCode,
    pub source_code: String,
    pub custom_input: String,
    pub limits: JobLimits,
}

#[derive(Debug, Clone)]
pub struct CustomRunOutcome {
    pub verdict: Verdict,
    pub result: CustomRunResult,
    pub compile_ms: u64,
    pub execution_ms: u64,
    pub pch_used: bool,
}

pub fn build_execute_spec(profile: &LanguageProfile, limits: &JobLimits) -> SandboxRunSpec {
    let command = expand_run_command(
        &profile.run_command,
        &profile.source_filename,
        &profile.executable_filename,
        limits.memory_limit_kb,
    );
    SandboxRunSpec {
        command,
        stdin_file: Some(STDIN_FILENAME.to_string()),
        stdout_file: Some(STDOUT_FILENAME.to_string()),
        stderr_file: Some(STDERR_FILENAME.to_string()),
        time_limit_ms: limits.time_limit_ms,
        wall_time_limit_ms: limits.wall_time_limit_ms,
        memory_limit_kb: limits.memory_limit_kb,
        stack_limit_kb: limits.memory_limit_kb,
        max_processes: profile.max_processes,
        max_file_size_kb: EXECUTE_FSIZE_KB,
        mounts: Vec::new(),
        env: sorted_env_pairs(&profile.run_env),
        enable_extra_time: true,
    }
}

pub async fn execute_custom_run(
    sandbox_factory: &Arc<dyn SandboxFactory>,
    languages: &LanguagesConfig,
    compiler: &SolutionCompiler,
    slot_index: u32,
    req: &CustomRunRequest,
) -> Result<CustomRunOutcome, WorkerError> {
    let profile = languages.profile(req.language)?;
    let compiled = compiler
        .compile(slot_index, profile, &req.source_code, &req.limits)
        .await?;

    if !compiled.succeeded {
        return Ok(CustomRunOutcome {
            verdict: Verdict::Ce,
            result: CustomRunResult {
                compile_output: compiled.compilation_output,
                stdout_text: String::new(),
                stderr_text: String::new(),
                time_ms: 0,
                memory_kb: 0,
            },
            compile_ms: compiled.compile_ms,
            execution_ms: 0,
            pch_used: compiled.pch_used,
        });
    }

    let exec_box = sandbox_factory.create_box(slot_index)?;
    exec_box.write_file(&profile.executable_filename, &compiled.executable_bytes)?;
    for (name, bytes) in &compiled.extra_artifacts {
        exec_box.write_file(name, bytes)?;
    }
    exec_box.set_executable_readonly(&profile.executable_filename)?;
    exec_box.write_file(STDIN_FILENAME, req.custom_input.as_bytes())?;

    let spec = build_execute_spec(profile, &req.limits);
    let started = Instant::now();
    let run_out = exec_box.run(&spec).await?;
    let execution_ms = started.elapsed().as_millis() as u64;

    Ok(CustomRunOutcome {
        verdict: run_out.verdict_override.unwrap_or(Verdict::Ok),
        result: CustomRunResult {
            compile_output: compiled.compilation_output,
            stdout_text: run_out.stdout_truncated,
            stderr_text: run_out.stderr_truncated,
            time_ms: run_out.execution.time_ms,
            memory_kb: run_out.execution.memory_kb,
        },
        compile_ms: compiled.compile_ms,
        execution_ms,
        pch_used: compiled.pch_used,
    })
}
