use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;
use std::sync::Arc;

use crate::config::LanguagesConfig;
use crate::contracts::{
    ExecutionResult, ExecutionStatus, GradingResultDetails, ManifestTestCase, TestCaseResult,
    TestGroupResult, Verdict,
};
use crate::engine::batch::{
    aggregate_grade, prepare_checker, record_failed_subtasks, should_skip_test_case, ActiveChecker,
    GradeOutcome, GradeRequest,
};
use crate::engine::compiler::SolutionCompiler;
use crate::error::WorkerError;
use crate::sandbox::SandboxFactory;

pub async fn grade_output_only(
    sandbox_factory: &Arc<dyn SandboxFactory>,
    languages: &LanguagesConfig,
    compiler: &SolutionCompiler,
    slot_index: u32,
    req: &GradeRequest,
) -> Result<GradeOutcome, WorkerError> {
    let outputs: HashMap<String, String> = serde_json::from_str(&req.source_code)
        .map_err(|err| WorkerError::InvalidInput(format!("invalid output-only payload: {err}")))?;

    let checker = prepare_checker(sandbox_factory, compiler, languages, slot_index, req).await?;

    let mut failed_subtasks = HashSet::new();
    let mut test_data_results = Vec::with_capacity(req.manifest.test_groups.len());

    for group in &req.manifest.test_groups {
        let mut case_results = Vec::with_capacity(group.test_cases.len());
        for tc in &group.test_cases {
            if should_skip_test_case(group.id, &tc.subtask_ids, &failed_subtasks) {
                case_results.push(TestCaseResult {
                    case_index: tc.case_index,
                    verdict: Verdict::Skp,
                    score: "0".to_string(),
                    subtask_ids: tc.subtask_ids.clone(),
                    execution_result: None,
                });
                continue;
            }

            let res = evaluate_output_only_case(&req.bundle_dir, tc, &checker, &outputs).await?;
            record_failed_subtasks(res.verdict, &tc.subtask_ids, &mut failed_subtasks);
            case_results.push(res);
        }
        test_data_results.push(TestGroupResult {
            test_group_id: group.id,
            test_case_results: case_results,
        });
    }

    let aggregated = aggregate_grade(&req.scoring, &req.manifest, &test_data_results);
    Ok(GradeOutcome {
        verdict: aggregated.verdict,
        raw_score: aggregated.raw_score,
        max_time_ms: 0,
        max_memory_kb: 0,
        details: GradingResultDetails {
            compilation_output: String::new(),
            test_data_results,
            subtask_results: aggregated.subtask_results,
        },
        compile_ms: 0,
        execution_ms: 0,
        pch_used: false,
    })
}

async fn evaluate_output_only_case(
    bundle_dir: &Path,
    tc: &ManifestTestCase,
    checker: &ActiveChecker,
    outputs: &HashMap<String, String>,
) -> Result<TestCaseResult, WorkerError> {
    let contestant_output = lookup_contestant_output(tc, outputs);
    let (verdict, score) = match contestant_output {
        None => (Verdict::Wa, "0".to_string()),
        Some(actual_text) => {
            let input_bytes = fs::read(bundle_dir.join(&tc.input))?;
            let expected_bytes = if tc.output.is_empty() {
                Vec::new()
            } else {
                fs::read(bundle_dir.join(&tc.output))?
            };
            let checked = checker
                .check(&input_bytes, &expected_bytes, actual_text.as_bytes())
                .await?;
            (checked.verdict, checked.score_str)
        }
    };

    Ok(TestCaseResult {
        case_index: tc.case_index,
        verdict,
        score,
        subtask_ids: tc.subtask_ids.clone(),
        execution_result: Some(ExecutionResult {
            status: ExecutionStatus::ZeroExitCode,
            time_ms: 0,
            wall_time_ms: 0,
            memory_kb: 0,
            exit_signal: None,
            is_killed: false,
        }),
    })
}

fn lookup_contestant_output<'a>(
    tc: &ManifestTestCase,
    outputs: &'a HashMap<String, String>,
) -> Option<&'a str> {
    if !tc.output.is_empty() {
        if let Some(name) = Path::new(&tc.output).file_name().and_then(|n| n.to_str()) {
            if let Some(found) = outputs.get(name) {
                return Some(found.as_str());
            }
        }
    }
    if let Some(stem) = Path::new(&tc.input).file_stem().and_then(|s| s.to_str()) {
        if let Some(found) = outputs.get(&format!("{stem}.out")) {
            return Some(found.as_str());
        }
        if let Some(found) = outputs.get(stem) {
            return Some(found.as_str());
        }
    }
    None
}
