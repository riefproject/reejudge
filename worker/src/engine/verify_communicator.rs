use std::path::Path;

use crate::config::LanguagesConfig;
use crate::contracts::{BundleManifest, JobLimits};
use crate::engine::compiler::SolutionCompiler;
use crate::engine::verify_checker::{verify_helper_program, VerifyCheckerOutcome};
use crate::error::WorkerError;

pub async fn verify_communicator(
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
        manifest.communicator.as_ref(),
        "manifest does not declare a communicator",
        "communicator",
        "Communicator compiled and passed verification.",
        limits,
    )
    .await
}
