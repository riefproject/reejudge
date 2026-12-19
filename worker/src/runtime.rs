use std::sync::{Arc, Mutex};
use std::time::Duration;

use tokio::sync::{watch, Semaphore};
use tokio::task::JoinSet;

use crate::bundle::BundleStore;
use crate::dispatcher::JobDispatcher;
use crate::engine::batch::BatchEngine;
use crate::error::WorkerError;
use crate::queue::{QueueClient, QueuedJob, RECLAIM_MIN_IDLE_MS};

const DEQUEUE_BLOCK_MS: usize = 2_000;
const REAPER_INTERVAL_SECS: u64 = 30;

struct SlotPool {
    free: Mutex<Vec<u32>>,
}

impl SlotPool {
    fn new(concurrency: usize) -> Self {
        let slots = (0..concurrency as u32).rev().collect();
        Self {
            free: Mutex::new(slots),
        }
    }

    fn acquire(&self) -> u32 {
        self.free
            .lock()
            .ok()
            .and_then(|mut guard| guard.pop())
            .unwrap_or(0)
    }

    fn release(&self, slot: u32) {
        if let Ok(mut guard) = self.free.lock() {
            guard.push(slot);
        }
    }
}

pub struct WorkerRuntime {
    concurrency: usize,
    queue: Arc<dyn QueueClient>,
    dispatcher: Arc<JobDispatcher>,
    slots: Arc<SlotPool>,
}

impl WorkerRuntime {
    pub fn new(
        worker_id: String,
        concurrency: usize,
        queue: Arc<dyn QueueClient>,
        bundle_store: Arc<dyn BundleStore>,
        engine: Arc<BatchEngine>,
    ) -> Self {
        let safe_concurrency = concurrency.max(1);
        let dispatcher = Arc::new(JobDispatcher::new(
            worker_id,
            Arc::clone(&queue),
            bundle_store,
            engine,
        ));
        Self {
            concurrency: safe_concurrency,
            queue,
            dispatcher,
            slots: Arc::new(SlotPool::new(safe_concurrency)),
        }
    }

    pub async fn run(
        self: Arc<Self>,
        mut shutdown: watch::Receiver<bool>,
        shutdown_timeout: Duration,
    ) -> Result<(), WorkerError> {
        self.queue.ensure_groups().await?;

        let semaphore = Arc::new(Semaphore::new(self.concurrency));
        let mut in_flight: JoinSet<()> = JoinSet::new();
        let reaper_handle = self.spawn_reaper(Arc::clone(&semaphore), shutdown.clone());

        while !*shutdown.borrow() {
            let permit = tokio::select! {
                _ = shutdown.changed() => break,
                acquired = Arc::clone(&semaphore).acquire_owned() => match acquired {
                    Ok(p) => p,
                    Err(_) => break,
                },
            };

            let maybe_job = tokio::select! {
                _ = shutdown.changed() => {
                    drop(permit);
                    break;
                }
                res = self.queue.dequeue_next(DEQUEUE_BLOCK_MS) => match res {
                    Ok(job) => job,
                    Err(err) => {
                        tracing::error!(error = %err, "dequeue failed; backing off");
                        drop(permit);
                        tokio::time::sleep(Duration::from_millis(250)).await;
                        continue;
                    }
                },
            };

            let Some(job) = maybe_job else {
                drop(permit);
                continue;
            };

            let runtime = Arc::clone(&self);
            let slot_index = self.slots.acquire();
            in_flight.spawn(async move {
                runtime.dispatcher.handle_job(slot_index, job).await;
                runtime.slots.release(slot_index);
                drop(permit);
            });
        }

        let _ = reaper_handle.await;
        drain_in_flight(&mut in_flight, shutdown_timeout).await;
        Ok(())
    }

    pub async fn handle_job(&self, slot_index: u32, job: QueuedJob) {
        self.dispatcher.handle_job(slot_index, job).await;
    }

    fn spawn_reaper(
        self: &Arc<Self>,
        semaphore: Arc<Semaphore>,
        mut shutdown: watch::Receiver<bool>,
    ) -> tokio::task::JoinHandle<()> {
        let runtime = Arc::clone(self);
        tokio::spawn(async move {
            let mut interval = tokio::time::interval(Duration::from_secs(REAPER_INTERVAL_SECS));
            interval.tick().await;
            loop {
                tokio::select! {
                    _ = shutdown.changed() => break,
                    _ = interval.tick() => {
                        runtime.reap_once(&semaphore).await;
                    }
                }
            }
        })
    }

    async fn reap_once(&self, semaphore: &Arc<Semaphore>) {
        let Ok(reclaimed) = self.queue.reclaim_stale_jobs(RECLAIM_MIN_IDLE_MS).await else {
            return;
        };
        for job in reclaimed {
            if JobDispatcher::is_poison_pill(&job) {
                self.dispatcher.send_dead_letter(&job).await;
                continue;
            }
            if let Ok(permit) = Arc::clone(semaphore).acquire_owned().await {
                let slot_index = self.slots.acquire();
                self.dispatcher.handle_job(slot_index, job).await;
                self.slots.release(slot_index);
                drop(permit);
            }
        }
    }
}

async fn drain_in_flight(in_flight: &mut JoinSet<()>, timeout: Duration) {
    let _ = tokio::time::timeout(timeout, async {
        while in_flight.join_next().await.is_some() {}
    })
    .await;
}
