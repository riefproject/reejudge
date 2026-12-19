use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::checker::CheckerOutcome;
use crate::config::{LanguageProfile, LanguagesConfig};
use crate::contracts::{BundleManifest, JobLimits, LanguageCode};
use crate::engine::compiler::{expand_placeholders, SolutionCompiler};
use crate::error::WorkerError;
use crate::sandbox::{Sandbox, SandboxFactory, SandboxMount, SandboxRunSpec};

pub const CHECKER_TIME_LIMIT_MS: u64 = 10_000;
pub const CHECKER_WALL_TIME_LIMIT_MS: u64 = 15_000;
pub const CHECKER_MEMORY_LIMIT_KB: u64 = 524_288;
pub const CHECKER_STACK_LIMIT_KB: u64 = 524_288;
pub const CHECKER_FSIZE_KB: u64 = 65_536;
pub const CHECKER_BOX_SLOT_OFFSET: u32 = 100;

const CHECKER_INPUT_FILE: &str = "tc.in";
const CHECKER_EXPECTED_FILE: &str = "tc.out";
const CHECKER_ACTUAL_FILE: &str = "contestant.out";
const CHECKER_STDOUT_FILE: &str = "checker.stdout";
const CHECKER_STDERR_FILE: &str = "checker.stderr";

pub fn parse_custom_checker_output(stdout: &str) -> Result<CheckerOutcome, WorkerError> {
    let mut lines = stdout
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty());
    let Some(first_line) = lines.next() else {
        return Err(WorkerError::Checker(
            "custom checker produced empty output".into(),
        ));
    };

    if first_line == "AC" {
        return Ok(CheckerOutcome::accepted());
    }
    if first_line == "WA" {
        return Ok(CheckerOutcome::wrong_answer());
    }
    if first_line == "OK" {
        // 2-line Judgels format: OK\n<points_or_percent> [feedback]
        let Some(score_line) = lines.next() else {
            return Err(WorkerError::Checker(
                "custom checker OK verdict missing score line".into(),
            ));
        };
        let Some(token) = score_line.split_whitespace().next() else {
            return Err(WorkerError::Checker(
                "custom checker OK score line is empty".into(),
            ));
        };
        return parse_ok_score_token(token);
    }

    // 1-line format: OK <points_or_percent> [feedback]
    let mut parts = first_line.split_whitespace();
    if parts.next() == Some("OK") {
        let Some(token) = parts.next() else {
            return Err(WorkerError::Checker(
                "custom checker single-line OK missing score token".into(),
            ));
        };
        return parse_ok_score_token(token);
    }

    Err(WorkerError::Checker(format!(
        "unrecognized custom checker verdict line: '{first_line}'"
    )))
}

fn parse_ok_score_token(token: &str) -> Result<CheckerOutcome, WorkerError> {
    if let Some(pct_raw) = token.strip_suffix('%') {
        let pct = pct_raw.parse::<f64>().map_err(|_| {
            WorkerError::Checker(format!("invalid custom checker percent token: '{token}'"))
        })?;
        if !pct.is_finite() || !(0.0..=100.0).contains(&pct) {
            return Err(WorkerError::Checker(format!(
                "out-of-range custom checker percent: '{token}'"
            )));
        }
        return Ok(CheckerOutcome::ok_percent(pct));
    }

    let pts = token.parse::<f64>().map_err(|_| {
        WorkerError::Checker(format!("invalid custom checker score token: '{token}'"))
    })?;
    if !pts.is_finite() || pts < 0.0 {
        return Err(WorkerError::Checker(format!(
            "negative or non-finite custom checker score: '{token}'"
        )));
    }
    Ok(CheckerOutcome::ok_points(pts))
}

pub struct CustomCheckerRunner {
    checker_box: Box<dyn Sandbox>,
    executable_filename: String,
    run_spec: SandboxRunSpec,
}

impl CustomCheckerRunner {
    pub async fn prepare(
        sandbox_factory: &Arc<dyn SandboxFactory>,
        compiler: &SolutionCompiler,
        languages: &LanguagesConfig,
        slot_index: u32,
        bundle_dir: &Path,
        manifest: &BundleManifest,
        limits: &JobLimits,
    ) -> Result<Self, WorkerError> {
        let scorer = manifest.custom_scorer.as_ref().ok_or_else(|| {
            WorkerError::Checker("CUSTOM_SCORER requested but manifest has no custom_scorer".into())
        })?;
        let scorer_path = resolve_safe_scorer_path(bundle_dir, &scorer.path)?;
        let scorer_source = fs::read_to_string(&scorer_path).map_err(|err| {
            WorkerError::Checker(format!(
                "failed reading custom scorer '{}': {err}",
                scorer.path
            ))
        })?;

        let profile = languages.profile(scorer.language)?;
        let compile_slot = slot_index.saturating_add(CHECKER_BOX_SLOT_OFFSET);
        let compiled = compiler
            .compile(compile_slot, profile, &scorer_source, limits)
            .await?;
        if !compiled.succeeded {
            return Err(WorkerError::Checker(format!(
                "custom scorer failed compilation: {}",
                compiled.compilation_output
            )));
        }

        let checker_box = sandbox_factory.create_box(compile_slot)?;
        checker_box.write_file(&profile.executable_filename, &compiled.executable_bytes)?;
        checker_box.set_executable_readonly(&profile.executable_filename)?;

        let run_spec = build_checker_run_spec(profile, bundle_dir, CHECKER_TIME_LIMIT_MS);
        Ok(Self {
            checker_box,
            executable_filename: profile.executable_filename.clone(),
            run_spec,
        })
    }

    pub fn with_time_limit_ms(mut self, time_limit_ms: u64) -> Self {
        self.run_spec.time_limit_ms = time_limit_ms.max(1);
        self.run_spec.wall_time_limit_ms = time_limit_ms.saturating_add(5_000);
        self
    }

    pub async fn check(
        &self,
        input: &[u8],
        expected: &[u8],
        actual: &[u8],
    ) -> Result<CheckerOutcome, WorkerError> {
        self.checker_box
            .remove_all_files_except(&[&self.executable_filename])?;
        self.checker_box.write_file(CHECKER_INPUT_FILE, input)?;
        self.checker_box
            .write_file(CHECKER_EXPECTED_FILE, expected)?;
        self.checker_box.write_file(CHECKER_ACTUAL_FILE, actual)?;

        let run_out = match self.checker_box.run(&self.run_spec).await {
            Ok(out) => out,
            Err(_) => return Ok(CheckerOutcome::system_error()),
        };

        if run_out.verdict_override.is_some() {
            return Ok(CheckerOutcome::system_error());
        }

        Ok(parse_custom_checker_output(&run_out.stdout_truncated)
            .unwrap_or_else(|_| CheckerOutcome::system_error()))
    }
}

pub fn resolve_safe_scorer_path(
    bundle_dir: &Path,
    scorer_rel: &str,
) -> Result<PathBuf, WorkerError> {
    let rel = Path::new(scorer_rel);
    if scorer_rel.is_empty()
        || rel.is_absolute()
        || rel
            .components()
            .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err(WorkerError::Checker(format!(
            "unsafe custom scorer path: '{scorer_rel}'"
        )));
    }
    let full = bundle_dir.join(rel);
    if !full.is_file() {
        return Err(WorkerError::Checker(format!(
            "custom scorer file not found in bundle: '{scorer_rel}'"
        )));
    }
    Ok(full)
}

pub fn build_checker_run_spec(
    profile: &LanguageProfile,
    bundle_dir: &Path,
    time_limit_ms: u64,
) -> SandboxRunSpec {
    let mut command = expand_placeholders(
        &profile.run_command,
        &profile.source_filename,
        &profile.executable_filename,
    );
    command.push(CHECKER_INPUT_FILE.to_string());
    command.push(CHECKER_EXPECTED_FILE.to_string());
    command.push(CHECKER_ACTUAL_FILE.to_string());

    SandboxRunSpec {
        command,
        stdin_file: None,
        stdout_file: Some(CHECKER_STDOUT_FILE.to_string()),
        stderr_file: Some(CHECKER_STDERR_FILE.to_string()),
        time_limit_ms,
        wall_time_limit_ms: CHECKER_WALL_TIME_LIMIT_MS,
        memory_limit_kb: CHECKER_MEMORY_LIMIT_KB,
        stack_limit_kb: CHECKER_STACK_LIMIT_KB,
        max_processes: profile.max_processes,
        max_file_size_kb: CHECKER_FSIZE_KB,
        mounts: vec![SandboxMount {
            host_path: bundle_dir.to_path_buf(),
            sandbox_path: "/testdata".to_string(),
            read_only: true,
        }],
        env: Vec::new(),
        enable_extra_time: true,
    }
}

pub fn is_supported_checker_language(lang: LanguageCode) -> bool {
    matches!(lang, LanguageCode::Cpp20 | LanguageCode::Py312)
}
