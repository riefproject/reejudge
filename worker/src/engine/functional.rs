use std::collections::HashSet;
use std::fs;
use std::path::Path;
use std::sync::Arc;
use std::time::Instant;

use crate::config::{LanguageProfile, LanguagesConfig};
use crate::contracts::{BundleManifest, CustomRunResult, LanguageCode, Verdict};
use crate::engine::batch::{
    aggregate_grade, compile_error_outcome, prepare_checker, EvaluationContext, GradeOutcome,
    GradeRequest, RunMetrics,
};
use crate::engine::compiler::SolutionCompiler;
use crate::engine::custom_run::{
    build_execute_spec, CustomRunOutcome, CustomRunRequest, STDIN_FILENAME,
};
use crate::error::WorkerError;
use crate::sandbox::{Sandbox, SandboxFactory};

pub fn load_grader_support_files(
    bundle_dir: &Path,
    manifest: &BundleManifest,
    language: LanguageCode,
) -> Result<Vec<(String, Vec<u8>)>, WorkerError> {
    let paths = manifest.graders.get(&language).ok_or_else(|| {
        WorkerError::InvalidInput(format!("missing functional grader files for {language:?}"))
    })?;
    let mut files = Vec::with_capacity(paths.len());
    for rel_path in paths {
        let full_path = bundle_dir.join(rel_path);
        let name = Path::new(rel_path)
            .file_name()
            .and_then(|n| n.to_str())
            .ok_or_else(|| {
                WorkerError::InvalidInput(format!("invalid grader filename: {rel_path}"))
            })?
            .to_string();
        files.push((name, fs::read(full_path)?));
    }
    Ok(files)
}

fn resolve_functional_runtime_profile(
    profile: &LanguageProfile,
    support_files: &[(String, Vec<u8>)],
    extra_artifacts: &[(String, Vec<u8>)],
) -> (LanguageProfile, Vec<String>) {
    let mut runtime = profile.clone();
    if profile.source_filename == "main.py" && support_files.iter().any(|(n, _)| n == "grader.py") {
        runtime.executable_filename = "grader.py".to_string();
    } else if profile.source_filename == "main.js"
        && support_files.iter().any(|(n, _)| n == "grader.js")
    {
        runtime.executable_filename = "grader.js".to_string();
    } else if profile.source_filename == "Main.java"
        && support_files.iter().any(|(n, _)| n == "Grader.java")
    {
        if let Some(last) = runtime.run_command.last_mut() {
            if last == "Main" {
                *last = "Grader".to_string();
            }
        }
    }

    let mut keep_names = Vec::new();
    if matches!(
        profile.source_filename.as_str(),
        "main.py" | "main.js" | "Main.java"
    ) {
        for (name, _) in support_files {
            if !keep_names.contains(name) {
                keep_names.push(name.clone());
            }
        }
    }
    for (name, _) in extra_artifacts {
        if !keep_names.contains(name) {
            keep_names.push(name.clone());
        }
    }
    if !keep_names.contains(&profile.executable_filename) {
        keep_names.push(profile.executable_filename.clone());
    }
    if !keep_names.contains(&runtime.executable_filename) {
        keep_names.push(runtime.executable_filename.clone());
    }
    (runtime, keep_names)
}

fn prepare_functional_exec_box(
    sandbox_factory: &Arc<dyn SandboxFactory>,
    slot_index: u32,
    artifact_filename: &str,
    entry_filename: &str,
    executable_bytes: &[u8],
    extra_artifacts: &[(String, Vec<u8>)],
    support_files: &[(String, Vec<u8>)],
) -> Result<Box<dyn Sandbox>, WorkerError> {
    let exec_box = sandbox_factory.create_box(slot_index)?;
    for (name, bytes) in support_files {
        exec_box.write_file(name, bytes)?;
    }
    exec_box.write_file(artifact_filename, executable_bytes)?;
    for (name, bytes) in extra_artifacts {
        exec_box.write_file(name, bytes)?;
    }
    exec_box.set_executable_readonly(entry_filename)?;
    Ok(exec_box)
}

pub async fn grade_functional(
    sandbox_factory: &Arc<dyn SandboxFactory>,
    languages: &LanguagesConfig,
    compiler: &SolutionCompiler,
    slot_index: u32,
    req: &GradeRequest,
) -> Result<GradeOutcome, WorkerError> {
    let profile = languages.profile(req.language)?;
    let support_files = load_grader_support_files(&req.bundle_dir, &req.manifest, req.language)?;
    let compiled = compiler
        .compile_with_support_files(
            slot_index,
            profile,
            &req.source_code,
            &support_files,
            &req.limits,
        )
        .await?;

    if !compiled.succeeded {
        return Ok(compile_error_outcome(compiled));
    }

    let checker = prepare_checker(sandbox_factory, compiler, languages, slot_index, req).await?;
    let (runtime_profile, keep_names) =
        resolve_functional_runtime_profile(profile, &support_files, &compiled.extra_artifacts);
    let exec_box = prepare_functional_exec_box(
        sandbox_factory,
        slot_index,
        &profile.executable_filename,
        &runtime_profile.executable_filename,
        &compiled.executable_bytes,
        &compiled.extra_artifacts,
        &support_files,
    )?;
    let run_spec = build_execute_spec(&runtime_profile, &req.limits);

    let keep_refs: Vec<&str> = keep_names.iter().map(String::as_str).collect();
    let eval_ctx = EvaluationContext {
        exec_box: exec_box.as_ref(),
        checker: &checker,
        run_spec: &run_spec,
        executable_filename: &runtime_profile.executable_filename,
        keep_filenames: &keep_refs,
        bundle_dir: &req.bundle_dir,
    };

    let mut failed_subtasks = HashSet::new();
    let mut metrics = RunMetrics::default();
    let mut test_data_results = Vec::with_capacity(req.manifest.test_groups.len());

    for group in &req.manifest.test_groups {
        let group_res = eval_ctx
            .evaluate_group(group, &mut failed_subtasks, &mut metrics)
            .await?;
        test_data_results.push(group_res);
    }

    let aggregated = aggregate_grade(&req.scoring, &req.manifest, &test_data_results);
    Ok(GradeOutcome {
        verdict: aggregated.verdict,
        raw_score: aggregated.raw_score,
        max_time_ms: metrics.max_time_ms,
        max_memory_kb: metrics.max_memory_kb,
        details: crate::contracts::GradingResultDetails {
            compilation_output: compiled.compilation_output,
            test_data_results,
            subtask_results: aggregated.subtask_results,
        },
        compile_ms: compiled.compile_ms,
        execution_ms: metrics.execution_ms,
        pch_used: compiled.pch_used,
    })
}

pub async fn run_functional_custom(
    sandbox_factory: &Arc<dyn SandboxFactory>,
    languages: &LanguagesConfig,
    compiler: &SolutionCompiler,
    slot_index: u32,
    bundle_dir: &Path,
    manifest: &BundleManifest,
    req: &CustomRunRequest,
) -> Result<CustomRunOutcome, WorkerError> {
    let profile = languages.profile(req.language)?;
    let support_files = load_grader_support_files(bundle_dir, manifest, req.language)?;
    let compiled = compiler
        .compile_with_support_files(
            slot_index,
            profile,
            &req.source_code,
            &support_files,
            &req.limits,
        )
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

    let (runtime_profile, _) =
        resolve_functional_runtime_profile(profile, &support_files, &compiled.extra_artifacts);
    let exec_box = prepare_functional_exec_box(
        sandbox_factory,
        slot_index,
        &profile.executable_filename,
        &runtime_profile.executable_filename,
        &compiled.executable_bytes,
        &compiled.extra_artifacts,
        &support_files,
    )?;
    exec_box.write_file(STDIN_FILENAME, req.custom_input.as_bytes())?;

    let spec = build_execute_spec(&runtime_profile, &req.limits);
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
