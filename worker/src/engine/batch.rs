use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Instant;

use crate::checker::custom::CustomCheckerRunner;
use crate::checker::{build_builtin_checker, Checker, CheckerOutcome};
use crate::config::{LanguageProfile, LanguagesConfig};
use crate::contracts::{
    BundleManifest, CheckerType, GradingResultDetails, JobLimits, JobScoring, LanguageCode,
    ManifestTestCase, ManifestTestGroup, ScoringStyle, TestCaseResult, TestGroupResult, Verdict,
};
use crate::engine::aggregator::{
    aggregate_batch_sum, aggregate_icpc, aggregate_subtasks_min, AggregatedGrade,
};
use crate::engine::compiler::{CompileOutcome, SolutionCompiler};
use crate::engine::custom_run::{
    build_execute_spec, execute_custom_run, STDIN_FILENAME, STDOUT_FILENAME,
};
use crate::engine::verify_checker::{verify_custom_checker, VerifyCheckerOutcome};
use crate::engine::verify_communicator::verify_communicator;
use crate::error::WorkerError;
use crate::sandbox::{Sandbox, SandboxFactory, SandboxRunSpec};

pub use crate::engine::custom_run::{CustomRunOutcome, CustomRunRequest};

#[derive(Debug, Clone)]
pub struct GradeRequest {
    pub language: LanguageCode,
    pub source_code: String,
    pub limits: JobLimits,
    pub scoring: JobScoring,
    pub bundle_dir: PathBuf,
    pub manifest: BundleManifest,
}

#[derive(Debug, Clone)]
pub struct GradeOutcome {
    pub verdict: Verdict,
    pub raw_score: f64,
    pub max_time_ms: u64,
    pub max_memory_kb: u64,
    pub details: GradingResultDetails,
    pub compile_ms: u64,
    pub execution_ms: u64,
    pub pch_used: bool,
}

#[derive(Default)]
pub(crate) struct RunMetrics {
    pub(crate) max_time_ms: u64,
    pub(crate) max_memory_kb: u64,
    pub(crate) execution_ms: u64,
}

pub struct BatchEngine {
    sandbox_factory: Arc<dyn SandboxFactory>,
    languages: Arc<LanguagesConfig>,
    compiler: SolutionCompiler,
}

impl BatchEngine {
    pub fn new(
        sandbox_factory: Arc<dyn SandboxFactory>,
        languages: Arc<LanguagesConfig>,
        pch_dir: PathBuf,
    ) -> Self {
        let compiler = SolutionCompiler::new(Arc::clone(&sandbox_factory), pch_dir);
        Self {
            sandbox_factory,
            languages,
            compiler,
        }
    }

    pub async fn grade_submission(
        &self,
        slot_index: u32,
        req: &GradeRequest,
    ) -> Result<GradeOutcome, WorkerError> {
        let profile = self.languages.profile(req.language)?;
        let compiled = self
            .compiler
            .compile(slot_index, profile, &req.source_code, &req.limits)
            .await?;

        if !compiled.succeeded {
            return Ok(compile_error_outcome(compiled));
        }

        let checker = prepare_checker(
            &self.sandbox_factory,
            &self.compiler,
            &self.languages,
            slot_index,
            req,
        )
        .await?;
        let exec_box = self.prepare_execute_box(
            slot_index,
            profile,
            &compiled.executable_bytes,
            &compiled.extra_artifacts,
        )?;
        let run_spec = build_execute_spec(profile, &req.limits);

        let mut keep_names: Vec<&str> = Vec::with_capacity(1 + compiled.extra_artifacts.len());
        keep_names.push(&profile.executable_filename);
        for (name, _) in &compiled.extra_artifacts {
            keep_names.push(name.as_str());
        }

        let eval_ctx = EvaluationContext {
            exec_box: exec_box.as_ref(),
            checker: &checker,
            run_spec: &run_spec,
            executable_filename: &profile.executable_filename,
            keep_filenames: &keep_names,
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
            details: GradingResultDetails {
                compilation_output: compiled.compilation_output,
                test_data_results,
                subtask_results: aggregated.subtask_results,
            },
            compile_ms: compiled.compile_ms,
            execution_ms: metrics.execution_ms,
            pch_used: compiled.pch_used,
        })
    }

    pub async fn run_custom(
        &self,
        slot_index: u32,
        req: &CustomRunRequest,
    ) -> Result<CustomRunOutcome, WorkerError> {
        execute_custom_run(
            &self.sandbox_factory,
            &self.languages,
            &self.compiler,
            slot_index,
            req,
        )
        .await
    }

    pub async fn verify_checker(
        &self,
        slot_index: u32,
        bundle_dir: &Path,
        manifest: &BundleManifest,
        limits: &JobLimits,
    ) -> Result<VerifyCheckerOutcome, WorkerError> {
        verify_custom_checker(
            &self.compiler,
            &self.languages,
            slot_index,
            bundle_dir,
            manifest,
            limits,
        )
        .await
    }

    pub async fn verify_communicator(
        &self,
        slot_index: u32,
        bundle_dir: &Path,
        manifest: &BundleManifest,
        limits: &JobLimits,
    ) -> Result<VerifyCheckerOutcome, WorkerError> {
        verify_communicator(
            &self.compiler,
            &self.languages,
            slot_index,
            bundle_dir,
            manifest,
            limits,
        )
        .await
    }

    pub async fn grade_output_only(
        &self,
        slot_index: u32,
        req: &GradeRequest,
    ) -> Result<GradeOutcome, WorkerError> {
        crate::engine::output_only::grade_output_only(
            &self.sandbox_factory,
            &self.languages,
            &self.compiler,
            slot_index,
            req,
        )
        .await
    }

    pub async fn grade_functional(
        &self,
        slot_index: u32,
        req: &GradeRequest,
    ) -> Result<GradeOutcome, WorkerError> {
        crate::engine::functional::grade_functional(
            &self.sandbox_factory,
            &self.languages,
            &self.compiler,
            slot_index,
            req,
        )
        .await
    }

    pub async fn grade_interactive(
        &self,
        slot_index: u32,
        req: &GradeRequest,
    ) -> Result<GradeOutcome, WorkerError> {
        crate::engine::interactive::grade_interactive(
            &self.sandbox_factory,
            &self.compiler,
            &self.languages,
            slot_index,
            req,
        )
        .await
    }

    pub async fn run_functional_custom(
        &self,
        slot_index: u32,
        bundle_dir: &Path,
        manifest: &BundleManifest,
        req: &CustomRunRequest,
    ) -> Result<CustomRunOutcome, WorkerError> {
        crate::engine::functional::run_functional_custom(
            &self.sandbox_factory,
            &self.languages,
            &self.compiler,
            slot_index,
            bundle_dir,
            manifest,
            req,
        )
        .await
    }

    fn prepare_execute_box(
        &self,
        slot_index: u32,
        profile: &LanguageProfile,
        executable_bytes: &[u8],
        extra_artifacts: &[(String, Vec<u8>)],
    ) -> Result<Box<dyn Sandbox>, WorkerError> {
        let exec_box = self.sandbox_factory.create_box(slot_index)?;
        exec_box.write_file(&profile.executable_filename, executable_bytes)?;
        for (name, bytes) in extra_artifacts {
            exec_box.write_file(name, bytes)?;
        }
        exec_box.set_executable_readonly(&profile.executable_filename)?;
        Ok(exec_box)
    }
}

pub(crate) fn compile_error_outcome(compiled: CompileOutcome) -> GradeOutcome {
    GradeOutcome {
        verdict: Verdict::Ce,
        raw_score: 0.0,
        max_time_ms: 0,
        max_memory_kb: 0,
        details: GradingResultDetails {
            compilation_output: compiled.compilation_output,
            test_data_results: Vec::new(),
            subtask_results: Vec::new(),
        },
        compile_ms: compiled.compile_ms,
        execution_ms: 0,
        pch_used: compiled.pch_used,
    }
}

pub(crate) fn skipped_case_result(tc: &ManifestTestCase) -> TestCaseResult {
    TestCaseResult {
        case_index: tc.case_index,
        verdict: Verdict::Skp,
        score: "*".to_string(),
        subtask_ids: tc.subtask_ids.clone(),
        execution_result: None,
    }
}

pub(crate) fn should_skip_test_case(
    group_id: i32,
    subtask_ids: &[i32],
    failed_subtasks: &HashSet<i32>,
) -> bool {
    group_id >= 1
        && !subtask_ids.is_empty()
        && subtask_ids
            .iter()
            .all(|sid| *sid >= 1 && failed_subtasks.contains(sid))
}

pub(crate) fn aggregate_grade(
    scoring: &JobScoring,
    manifest: &BundleManifest,
    test_data_results: &[TestGroupResult],
) -> AggregatedGrade {
    match scoring.style {
        ScoringStyle::Icpc => aggregate_icpc(test_data_results, scoring.max_score),
        ScoringStyle::Ioi if manifest.mode.has_subtasks() => {
            aggregate_subtasks_min(&manifest.subtasks, test_data_results, scoring.max_score)
        }
        ScoringStyle::Ioi => aggregate_batch_sum(test_data_results, scoring.max_score),
    }
}

pub(crate) async fn prepare_checker(
    sandbox_factory: &Arc<dyn SandboxFactory>,
    compiler: &SolutionCompiler,
    languages: &LanguagesConfig,
    slot_index: u32,
    req: &GradeRequest,
) -> Result<ActiveChecker, WorkerError> {
    if req.scoring.checker_type == CheckerType::CustomScorer {
        let runner = CustomCheckerRunner::prepare(
            sandbox_factory,
            compiler,
            languages,
            slot_index,
            &req.bundle_dir,
            &req.manifest,
            &req.limits,
        )
        .await?;
        return Ok(ActiveChecker::Custom(Box::new(runner)));
    }
    let builtin = build_builtin_checker(req.scoring.checker_type, req.scoring.float_epsilon)?;
    Ok(ActiveChecker::Builtin(builtin))
}

pub(crate) fn record_failed_subtasks(
    verdict: Verdict,
    subtask_ids: &[i32],
    failed_subtasks: &mut HashSet<i32>,
) {
    if matches!(verdict, Verdict::Ac | Verdict::Ok | Verdict::Skp) {
        return;
    }
    for &sid in subtask_ids {
        if sid > 0 {
            failed_subtasks.insert(sid);
        }
    }
}

pub(crate) enum ActiveChecker {
    Builtin(Box<dyn Checker>),
    Custom(Box<CustomCheckerRunner>),
}

impl ActiveChecker {
    pub(crate) async fn check(
        &self,
        input: &[u8],
        expected: &[u8],
        actual: &[u8],
    ) -> Result<CheckerOutcome, WorkerError> {
        match self {
            Self::Builtin(checker) => checker.check(input, expected, actual),
            Self::Custom(runner) => runner.check(input, expected, actual).await,
        }
    }
}

pub(crate) struct EvaluationContext<'a> {
    pub(crate) exec_box: &'a dyn Sandbox,
    pub(crate) checker: &'a ActiveChecker,
    pub(crate) run_spec: &'a SandboxRunSpec,
    pub(crate) executable_filename: &'a str,
    pub(crate) keep_filenames: &'a [&'a str],
    pub(crate) bundle_dir: &'a Path,
}

impl EvaluationContext<'_> {
    pub(crate) async fn evaluate_group(
        &self,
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

            let res = self.evaluate_case(tc, metrics).await?;
            record_failed_subtasks(res.verdict, &tc.subtask_ids, failed_subtasks);
            case_results.push(res);
        }

        Ok(TestGroupResult {
            test_group_id: group.id,
            test_case_results: case_results,
        })
    }

    async fn evaluate_case(
        &self,
        tc: &ManifestTestCase,
        metrics: &mut RunMetrics,
    ) -> Result<TestCaseResult, WorkerError> {
        self.exec_box.remove_all_files_except(self.keep_filenames)?;
        let _ = self.executable_filename;
        let input_bytes = fs::read(self.bundle_dir.join(&tc.input))?;
        let expected_bytes = fs::read(self.bundle_dir.join(&tc.output))?;
        self.exec_box.write_file(STDIN_FILENAME, &input_bytes)?;

        let started = Instant::now();
        let run_out = self.exec_box.run(self.run_spec).await?;
        metrics.execution_ms += started.elapsed().as_millis() as u64;
        metrics.max_time_ms = metrics.max_time_ms.max(run_out.execution.time_ms);
        metrics.max_memory_kb = metrics.max_memory_kb.max(run_out.execution.memory_kb);

        let (verdict, score) = if let Some(override_v) = run_out.verdict_override {
            (override_v, "0".to_string())
        } else {
            let actual_bytes = self.exec_box.read_file(STDOUT_FILENAME).unwrap_or_default();
            let checked = self
                .checker
                .check(&input_bytes, &expected_bytes, &actual_bytes)
                .await?;
            (checked.verdict, checked.score_str)
        };

        Ok(TestCaseResult {
            case_index: tc.case_index,
            verdict,
            score,
            subtask_ids: tc.subtask_ids.clone(),
            execution_result: Some(run_out.execution),
        })
    }
}
