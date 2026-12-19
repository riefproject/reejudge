use thiserror::Error;

#[derive(Debug, Error)]
pub enum WorkerError {
    #[error("configuration error: {0}")]
    Config(String),

    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),

    #[error("JSON serialization error: {0}")]
    Json(#[from] serde_json::Error),

    #[error("TOML parsing error: {0}")]
    Toml(#[from] toml::de::Error),

    #[error("sandbox error: {0}")]
    Sandbox(String),

    #[error("bundle error: {0}")]
    Bundle(String),

    #[error("queue error: {0}")]
    Queue(String),

    #[error("checker error: {0}")]
    Checker(String),

    #[error("invalid input: {0}")]
    InvalidInput(String),
}
