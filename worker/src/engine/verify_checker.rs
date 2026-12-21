use std::fs;
use std::path::Path;

use crate::checker::custom::{
    is_supported_checker_language, resolve_safe_scorer_path, CHECKER_BOX_SLOT_OFFSET,
};
use crate::config::LanguagesConfig;
use crate::contracts::{
    BundleManifest, CheckerVerificationResult, JobLimits, ManifestCustomScorer,
};
use crate::engine::compiler::SolutionCompiler;
use crate::error::WorkerError;
use crate::sandbox::{truncate_utf8_bytes, DEFAULT_OUTPUT_TRUNCATE_BYTES};

#[derive(Debug, Clone)]
pub struct VerifyCheckerOutcome {
    pub result: CheckerVerificationResult,
    pub compile_ms: u64,
    pub pch_used: bool,
}

pub async fn verify_custom_checker(
    compiler: &SolutionCompiler,
    languages: &LanguagesConfig,
    slot_index: u32,
    bundle_dir: &Path,
    manifest: &BundleManifest,
    limits: &JobLimits,
) -> Result<VerifyCheckerOutcome, WorkerError> {
    verify_helper_program(
        compiler,
        languages,
        slot_index,
        bundle_dir,
        manifest.custom_scorer.as_ref(),
        "manifest does not declare a custom_scorer",
        "custom checker",
        "Custom checker compiled and passed verification.",
        limits,
    )
    .await
}

#[allow(clippy::too_many_arguments)]
pub(crate) async fn verify_helper_program(
    compiler: &SolutionCompiler,
    languages: &LanguagesConfig,
    slot_index: u32,
    bundle_dir: &Path,
    program: Option<&ManifestCustomScorer>,
    missing_msg: &str,
    program_label: &str,
    success_msg: &str,
    limits: &JobLimits,
) -> Result<VerifyCheckerOutcome, WorkerError> {
    let Some(prog) = program else {
        return Ok(VerifyCheckerOutcome {
            result: CheckerVerificationResult {
                passed: false,
                log: missing_msg.to_string(),
            },
            compile_ms: 0,
            pch_used: false,
        });
    };

    if !is_supported_checker_language(prog.language) {
        return Ok(VerifyCheckerOutcome {
            result: CheckerVerificationResult {
                passed: false,
                log: format!("unsupported {program_label} language: {:?}", prog.language),
            },
            compile_ms: 0,
            pch_used: false,
        });
    }

    let program_path = match resolve_safe_scorer_path(bundle_dir, &prog.path) {
        Ok(path) => path,
        Err(err) => {
            return Ok(VerifyCheckerOutcome {
                result: CheckerVerificationResult {
                    passed: false,
                    log: truncate_utf8_bytes(
                        err.to_string().as_bytes(),
                        DEFAULT_OUTPUT_TRUNCATE_BYTES,
                    ),
                },
                compile_ms: 0,
                pch_used: false,
            });
        }
    };

    let source = fs::read_to_string(&program_path).map_err(|err| {
        WorkerError::Checker(format!(
            "failed reading {program_label} '{}': {err}",
            prog.path
        ))
    })?;

    let profile = languages.profile(prog.language)?;
    let compile_slot = slot_index.saturating_add(CHECKER_BOX_SLOT_OFFSET);
    let compiled = compiler
        .compile_helper_program(compile_slot, profile, &source, limits)
        .await?;

    let log = if compiled.succeeded {
        if compiled.compilation_output.is_empty() {
            success_msg.to_string()
        } else {
            compiled.compilation_output
        }
    } else {
        truncate_utf8_bytes(
            compiled.compilation_output.as_bytes(),
            DEFAULT_OUTPUT_TRUNCATE_BYTES,
        )
    };

    Ok(VerifyCheckerOutcome {
        result: CheckerVerificationResult {
            passed: compiled.succeeded,
            log,
        },
        compile_ms: compiled.compile_ms,
        pch_used: compiled.pch_used,
    })
}
