use std::sync::Arc;
use std::time::Duration;

use reejudge_worker::bundle::cache::LocalBundleCache;
use reejudge_worker::bundle::hmac_client::HmacBundleClient;
use reejudge_worker::bundle::zip_extract::ZipExtractLimits;
use reejudge_worker::config::{LanguagesConfig, SandboxMode, WorkerConfig};
use reejudge_worker::engine::batch::BatchEngine;
use reejudge_worker::pch::verify_pch_hit;
use reejudge_worker::queue::redis_streams::RedisStreamsQueueClient;
use reejudge_worker::runtime::WorkerRuntime;
use reejudge_worker::sandbox::fake::FakeSandboxFactory;
use reejudge_worker::sandbox::isolate::IsolateSandboxFactory;
use reejudge_worker::sandbox::SandboxFactory;
use tokio::sync::watch;
use tracing_subscriber::EnvFilter;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    tracing_subscriber::fmt()
        .json()
        .with_env_filter(EnvFilter::from_default_env())
        .init();

    let cfg = WorkerConfig::from_env()?;
    let languages = Arc::new(LanguagesConfig::from_path(&cfg.languages_config_path)?);
    let pch_ready = verify_pch_hit(&cfg.pch_dir, &languages);

    tracing::info!(
        worker_id = %cfg.worker_id,
        concurrency = cfg.worker_concurrency,
        sandbox_mode = ?cfg.sandbox_mode,
        pch_ready,
        "starting reejudge-worker"
    );

    let sandbox_factory: Arc<dyn SandboxFactory> = match cfg.sandbox_mode {
        SandboxMode::Isolate => Arc::new(IsolateSandboxFactory::new(cfg.isolate_box_id_offset)),
        SandboxMode::Fake => Arc::new(FakeSandboxFactory::system_temp(cfg.isolate_box_id_offset)),
    };

    let hmac_client = HmacBundleClient::new(
        cfg.lms_base_url.clone(),
        cfg.worker_api_key.clone(),
        cfg.worker_hmac_secret.clone(),
    )?;
    let max_cache_bytes = cfg.max_bundle_cache_mb.saturating_mul(1024 * 1024);
    let bundle_store = Arc::new(LocalBundleCache::new(
        cfg.bundle_cache_dir.clone(),
        max_cache_bytes,
        hmac_client,
        ZipExtractLimits::default(),
    ));
    let engine = Arc::new(BatchEngine::new(
        sandbox_factory,
        languages,
        cfg.pch_dir.clone(),
    ));
    let queue = Arc::new(RedisStreamsQueueClient::new(
        &cfg.redis_url,
        cfg.worker_id.clone(),
    )?);

    let runtime = Arc::new(WorkerRuntime::new(
        cfg.worker_id.clone(),
        cfg.worker_concurrency,
        queue,
        bundle_store,
        engine,
    ));

    let (shutdown_tx, shutdown_rx) = watch::channel(false);
    let shutdown_task = tokio::spawn(async move {
        wait_for_shutdown_signal().await;
        let _ = shutdown_tx.send(true);
    });

    let timeout = Duration::from_secs(cfg.graceful_shutdown_timeout_secs);
    runtime.run(shutdown_rx, timeout).await?;
    shutdown_task.abort();

    tracing::info!(worker_id = %cfg.worker_id, "reejudge-worker drained and stopped");
    Ok(())
}

async fn wait_for_shutdown_signal() {
    #[cfg(unix)]
    {
        if let Ok(mut term) =
            tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
        {
            tokio::select! {
                _ = tokio::signal::ctrl_c() => {}
                _ = term.recv() => {}
            }
            return;
        }
    }
    let _ = tokio::signal::ctrl_c().await;
}
