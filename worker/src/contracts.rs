use std::collections::HashMap;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum LanguageCode {
    #[serde(rename = "C")]
    C,
    #[serde(rename = "CPP20")]
    Cpp20,
    #[serde(rename = "PY312")]
    Py312,
    #[serde(rename = "JAVA21")]
    Java21,
    #[serde(rename = "NODE22")]
    Node22,
    #[serde(rename = "GO124")]
    Go124,
    #[serde(rename = "RUST")]
    Rust,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum JobKind {
    Submit,
    CustomRun,
    VerifyChecker,
    VerifyCommunicator,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum GradingStatus {
    PendingEnqueue,
    Queued,
    Running,
    Graded,
    SystemError,
    DeadLetter,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ScoringStyle {
    Icpc,
    Ioi,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum CheckerType {
    Diff,
    FloatEpsilon,
    CustomScorer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Verdict {
    Ac,
    Ok,
    Skp,
    Wa,
    Tle,
    Mle,
    Rte,
    Ce,
    Se,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ExecutionStatus {
    ZeroExitCode,
    NonzeroExitCode,
    TimedOut,
    MemoryLimitExceeded,
    KilledOnSignal,
    InternalError,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ManifestMode {
    Batch,
    BatchWithSubtasks,
    OutputOnly,
    OutputOnlyWithSubtasks,
    Functional,
    FunctionalWithSubtasks,
    Interactive,
    InteractiveWithSubtasks,
}

impl ManifestMode {
    pub fn has_subtasks(self) -> bool {
        matches!(
            self,
            Self::BatchWithSubtasks
                | Self::OutputOnlyWithSubtasks
                | Self::FunctionalWithSubtasks
                | Self::InteractiveWithSubtasks
        )
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct JobLimits {
    pub time_limit_ms: u64,
    pub memory_limit_kb: u64,
    pub wall_time_limit_ms: u64,
    pub compile_time_limit_ms: u64,
    pub compile_memory_limit_kb: u64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct JobScoring {
    pub style: ScoringStyle,
    pub max_score: f64,
    pub checker_type: CheckerType,
    pub float_epsilon: Option<f64>,
    pub checker_language: Option<LanguageCode>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct GradingJobMessage {
    pub schema_version: u32,
    pub job_id: String,
    pub job_kind: JobKind,
    pub submission_id: Option<i64>,
    pub grading_run_id: Option<i64>,
    pub custom_run_id: Option<i64>,
    pub bundle_id: Option<i64>,
    pub grading_type: String,
    pub problem_id: i64,
    pub bundle_sha256: Option<String>,
    pub language: LanguageCode,
    pub source_code: String,
    pub custom_input: Option<String>,
    pub limits: JobLimits,
    pub scoring: JobScoring,
    pub enqueued_at_ms: i64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ExecutionResult {
    pub status: ExecutionStatus,
    pub time_ms: u64,
    pub wall_time_ms: u64,
    pub memory_kb: u64,
    pub exit_signal: Option<i32>,
    pub is_killed: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TestCaseResult {
    pub case_index: u32,
    pub verdict: Verdict,
    pub score: String,
    pub subtask_ids: Vec<i32>,
    pub execution_result: Option<ExecutionResult>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TestGroupResult {
    pub test_group_id: i32,
    pub test_case_results: Vec<TestCaseResult>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SubtaskResult {
    pub subtask_id: i32,
    pub verdict: Verdict,
    pub score: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct GradingResultDetails {
    pub compilation_output: String,
    pub test_data_results: Vec<TestGroupResult>,
    pub subtask_results: Vec<SubtaskResult>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CustomRunResult {
    pub compile_output: String,
    pub stdout_text: String,
    pub stderr_text: String,
    pub time_ms: u64,
    pub memory_kb: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CheckerVerificationResult {
    pub passed: bool,
    pub log: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Telemetry {
    pub enqueued_at_ms: i64,
    pub picked_up_at_ms: i64,
    pub compile_ms: u64,
    pub execution_ms: u64,
    pub worker_finished_at_ms: i64,
    pub worker_id: String,
    pub pch_used: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct GradingResultMessage {
    pub schema_version: u32,
    pub job_id: String,
    pub idempotency_key: String,
    pub job_kind: JobKind,
    pub submission_id: Option<i64>,
    pub grading_run_id: Option<i64>,
    pub custom_run_id: Option<i64>,
    pub bundle_id: Option<i64>,
    pub status: GradingStatus,
    pub verdict: Option<Verdict>,
    pub raw_score: Option<f64>,
    pub max_time_ms: Option<u64>,
    pub max_memory_kb: Option<u64>,
    pub details: Option<GradingResultDetails>,
    pub custom_run_result: Option<CustomRunResult>,
    pub checker_verification_result: Option<CheckerVerificationResult>,
    pub telemetry: Telemetry,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ManifestSubtask {
    pub id: i32,
    pub points: f64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ManifestTestCase {
    pub case_index: u32,
    pub input: String,
    pub output: String,
    pub subtask_ids: Vec<i32>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ManifestTestGroup {
    pub id: i32,
    pub test_cases: Vec<ManifestTestCase>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ManifestCustomScorer {
    pub path: String,
    pub language: LanguageCode,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BundleManifest {
    pub schema_version: u32,
    pub mode: ManifestMode,
    pub subtasks: Vec<ManifestSubtask>,
    pub test_groups: Vec<ManifestTestGroup>,
    pub custom_scorer: Option<ManifestCustomScorer>,
    #[serde(default)]
    pub communicator: Option<ManifestCustomScorer>,
    #[serde(default)]
    pub graders: HashMap<LanguageCode, Vec<String>>,
}
