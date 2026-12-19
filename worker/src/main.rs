use reejudge_worker::config::{LanguagesConfig, WorkerConfig};
use tracing_subscriber::EnvFilter;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    tracing_subscriber::fmt()
        .json()
        .with_env_filter(EnvFilter::from_default_env())
        .init();

    let cfg = WorkerConfig::from_env()?;
    let languages = LanguagesConfig::from_path(&cfg.languages_config_path)?;

    tracing::info!(
        worker_id = %cfg.worker_id,
        concurrency = cfg.worker_concurrency,
        sandbox_mode = ?cfg.sandbox_mode,
        languages = languages.languages.len(),
        "reejudge-worker configuration loaded"
    );

    Ok(())
}
