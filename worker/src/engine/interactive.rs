use std::collections::HashSet;
use std::fs;
use std::path::Path;
use std::sync::Arc;
use std::time::Instant;

use crate::checker::custom::{
    is_supported_checker_language, parse_custom_checker_output, resolve_safe_scorer_path,
    CHECKER_BOX_SLOT_OFFSET,
};
use crate::checker::CheckerOutcome;
use crate::config::{LanguageProfile, LanguagesConfig};
use crate::contracts::{
    GradingResultDetails, JobLimits, ManifestTestCase, ManifestTestGroup, TestCaseResult,
    TestGroupResult, Verdict,
};
use crate::engine::batch::{
    aggregate_grade, compile_error_outcome, record_failed_subtasks, should_skip_test_case,
    skipped_case_result, GradeOutcome, GradeRequest, RunMetrics,
};
use crate::engine::compiler::{expand_run_command, sorted_env_pairs, SolutionCompiler};
use crate::engine::custom_run::build_execute_spec;
use crate::error::WorkerError;
use crate::sandbox::interactive_pipe::run_interactive_pair;
use crate::sandbox::{Sandbox, SandboxFactory, SandboxRunOutput, SandboxRunSpec};

const COMM_MEMORY_LIMIT_KB: u64 = 524_288;
const COMM_FSIZE_KB: u64 = 65_536;
const COMM_INPUT_FILE: &str = "tc.in";
const COMM_LOG_FILE: &str = "comm.log";
const COMM_STDERR_FILE: &str = "comm.stderr";
const CONTESTANT_STDERR_FILE: &str = "contestant.stderr";

struct PreparedCommunicator<'a> {
    profile: &'a LanguageProfile,
    executable_bytes: Vec<u8>,
}

pub async fn grade_interactive(
    sandbox_factory: &Arc<dyn SandboxFactory>,
    compiler: &SolutionCompiler,
    languages: &LanguagesConfig,
    slot_index: u32,
    req: &GradeRequest,
) -> Result<GradeOutcome, WorkerError> {
    let profile = languages.profile(req.language)?;
    let compiled = compiler
        .compile(slot_index, profile, &req.source_code, &req.limits)
        .await?;
    if !compiled.succeeded {
        return Ok(compile_error_outcome(compiled));
    }

    let comm = prepare_communicator(compiler, languages, slot_index, req).await?;

    let contestant_slot = slot_index.saturating_mul(2);
    let comm_slot = contestant_slot.saturating_add(1);
    let contestant_box = sandbox_factory.create_box(contestant_slot)?;
    contestant_box.write_file(&profile.executable_filename, &compiled.executable_bytes)?;
    for (name, bytes) in &compiled.extra_artifacts {
        contestant_box.write_file(name, bytes)?;
    }
    contestant_box.set_executable_readonly(&profile.executable_filename)?;

    let mut contestant_keep: Vec<&str> = Vec::with_capacity(1 + compiled.extra_artifacts.len());
    contestant_keep.push(&profile.executable_filename);
    for (name, _) in &compiled.extra_artifacts {
        contestant_keep.push(name.as_str());
    }

    let comm_box = sandbox_factory.create_box(comm_slot)?;
    comm_box.write_file(&comm.profile.executable_filename, &comm.executable_bytes)?;
    comm_box.set_executable_readonly(&comm.profile.executable_filename)?;

    let c_spec = build_interactive_contestant_spec(profile, &req.limits);
    let comm_spec = build_communicator_run_spec(comm.profile, &req.limits);

    let mut failed_subtasks: HashSet<i32> = HashSet::new();
    let mut metrics = RunMetrics::default();
    let mut test_data_results = Vec::with_capacity(req.manifest.test_groups.len());

    for group in &req.manifest.test_groups {
        let group_res = evaluate_interactive_group(
            &*contestant_box,
            &c_spec,
            &contestant_keep,
            &*comm_box,
            &comm_spec,
            &comm.profile.executable_filename,
            &req.bundle_dir,
            group,
            &mut failed_subtasks,
            &mut metrics,
        )
        .await?;
        test_data_results.push(group_res);
    }

    let aggregated = aggregate_grade(&req.scoring, &req.manifest, &test_data_results);
    Ok(GradeOutcome {
        verdict: aggregated.verdict,
        raw_score: aggregated.raw_score,
        max_time_ms: metrics.max_time_ms,
        max_memory_kb: metrics.max_memory_kb,
        details: GradingResultDetails {
            compilation_output: compiled.compilation_output,
            subtask_results: aggregated.subtask_results,
            test_data_results,
        },
        compile_ms: compiled.compile_ms,
        execution_ms: metrics.execution_ms,
        pch_used: compiled.pch_used,
    })
}

async fn prepare_communicator<'a>(
    compiler: &SolutionCompiler,
    languages: &'a LanguagesConfig,
    slot_index: u32,
    req: &GradeRequest,
) -> Result<PreparedCommunicator<'a>, WorkerError> {
    let comm = req.manifest.communicator.as_ref().ok_or_else(|| {
        WorkerError::Checker("interactive manifest missing communicator definition".into())
    })?;
    if !is_supported_checker_language(comm.language) {
        return Err(WorkerError::Checker(format!(
            "unsupported communicator language: {:?}",
            comm.language
        )));
    }
    let comm_path = resolve_safe_scorer_path(&req.bundle_dir, &comm.path)?;
    let source = fs::read_to_string(&comm_path).map_err(|err| {
        WorkerError::Checker(format!(
            "failed reading communicator '{}': {err}",
            comm.path
        ))
    })?;
    let profile = languages.profile(comm.language)?;
    let compile_slot = slot_index.saturating_add(CHECKER_BOX_SLOT_OFFSET);
    let compiled = compiler
        .compile_helper_program(compile_slot, profile, &source, &req.limits)
        .await?;
    if !compiled.succeeded {
        return Err(WorkerError::Checker(format!(
            "communicator compilation failed: {}",
            compiled.compilation_output
        )));
    }
    Ok(PreparedCommunicator {
        profile,
        executable_bytes: compiled.executable_bytes,
    })
}

#[allow(clippy::too_many_arguments)]
async fn evaluate_interactive_group(
    contestant_box: &dyn Sandbox,
    c_spec: &SandboxRunSpec,
    c_keep: &[&str],
    comm_box: &dyn Sandbox,
    comm_spec: &SandboxRunSpec,
    comm_exec: &str,
    bundle_dir: &Path,
    group: &ManifestTestGroup,
    failed_subtasks: &mut HashSet<i32>,
    metrics: &mut RunMetrics,
) -> Result<TestGroupResult, WorkerError> {
    let mut case_results = Vec::with_capacity(group.test_cases.len());
    for tc in &group.test_cases {
        if should_skip_test_case(group.id, &tc.subtask_ids, failed_subtasks) {
            case_results.push(skipped_case_result(tc));
            continue;
        }
        let case_res = evaluate_interactive_case(
            contestant_box,
            c_spec,
            c_keep,
            comm_box,
            comm_spec,
            comm_exec,
            bundle_dir,
            tc,
            metrics,
        )
        .await?;
        record_failed_subtasks(case_res.verdict, &tc.subtask_ids, failed_subtasks);
        case_results.push(case_res);
    }
    Ok(TestGroupResult {
        test_group_id: group.id,
        test_case_results: case_results,
    })
}

#[allow(clippy::too_many_arguments)]
async fn evaluate_interactive_case(
    contestant_box: &dyn Sandbox,
    c_spec: &SandboxRunSpec,
    c_keep: &[&str],
    comm_box: &dyn Sandbox,
    comm_spec: &SandboxRunSpec,
    comm_exec: &str,
    bundle_dir: &Path,
    tc: &ManifestTestCase,
    metrics: &mut RunMetrics,
) -> Result<TestCaseResult, WorkerError> {
    contestant_box.remove_all_files_except(c_keep)?;
    comm_box.remove_all_files_except(&[comm_exec])?;

    let input_bytes = fs::read(bundle_dir.join(&tc.input))?;
    comm_box.write_file(COMM_INPUT_FILE, &input_bytes)?;

    let started = Instant::now();
    let (c_out, comm_out) =
        run_interactive_pair(contestant_box, c_spec, comm_box, comm_spec).await?;
    metrics.execution_ms = metrics
        .execution_ms
        .saturating_add(started.elapsed().as_millis() as u64);
    metrics.max_time_ms = metrics.max_time_ms.max(c_out.execution.time_ms);
    metrics.max_memory_kb = metrics.max_memory_kb.max(c_out.execution.memory_kb);

    let comm_log = comm_box
        .read_file(COMM_LOG_FILE)
        .map(|b| String::from_utf8_lossy(&b).into_owned())
        .unwrap_or_default();
    let outcome = resolve_interactive_verdict(&c_out, &comm_out, &comm_log);

    Ok(TestCaseResult {
        case_index: tc.case_index,
        verdict: outcome.verdict,
        score: outcome.score_str,
        subtask_ids: tc.subtask_ids.clone(),
        execution_result: Some(c_out.execution),
    })
}

fn non_ac_outcome(verdict: Verdict) -> CheckerOutcome {
    CheckerOutcome {
        verdict,
        score_str: "*".to_string(),
        custom_points: None,
        custom_percent: None,
    }
}

fn resolve_interactive_verdict(
    c_out: &SandboxRunOutput,
    comm_out: &SandboxRunOutput,
    comm_log: &str,
) -> CheckerOutcome {
    if let Some(verdict @ (Verdict::Tle | Verdict::Mle)) = c_out.verdict_override {
        return non_ac_outcome(verdict);
    }
    if comm_out.verdict_override.is_some() {
        return non_ac_outcome(Verdict::Se);
    }
    let verdict_text = if !comm_log.trim().is_empty() {
        comm_log
    } else {
        &comm_out.stderr_truncated
    };
    match parse_custom_checker_output(verdict_text) {
        Ok(outcome) => outcome,
        Err(_) if c_out.verdict_override == Some(Verdict::Rte) => non_ac_outcome(Verdict::Rte),
        Err(_) => non_ac_outcome(Verdict::Se),
    }
}

fn build_interactive_contestant_spec(
    profile: &LanguageProfile,
    limits: &JobLimits,
) -> SandboxRunSpec {
    let mut spec = build_execute_spec(profile, limits);
    spec.stdin_file = None;
    spec.stdout_file = None;
    spec.stderr_file = Some(CONTESTANT_STDERR_FILE.to_string());
    spec
}

fn build_communicator_run_spec(profile: &LanguageProfile, limits: &JobLimits) -> SandboxRunSpec {
    let mut command = expand_run_command(
        &profile.run_command,
        &profile.source_filename,
        &profile.executable_filename,
        COMM_MEMORY_LIMIT_KB,
    );
    command.push(COMM_INPUT_FILE.to_string());
    command.push(COMM_LOG_FILE.to_string());

    let time_limit_ms = limits.time_limit_ms.saturating_mul(2).max(5_000);
    let wall_time_limit_ms = limits.wall_time_limit_ms.saturating_mul(2).max(10_000);
    SandboxRunSpec {
        command,
        stdin_file: None,
        stdout_file: None,
        stderr_file: Some(COMM_STDERR_FILE.to_string()),
        time_limit_ms,
        wall_time_limit_ms,
        memory_limit_kb: COMM_MEMORY_LIMIT_KB,
        stack_limit_kb: COMM_MEMORY_LIMIT_KB,
        max_processes: profile.max_processes,
        max_file_size_kb: COMM_FSIZE_KB,
        mounts: Vec::new(),
        env: sorted_env_pairs(&profile.run_env),
        enable_extra_time: false,
    }
}
