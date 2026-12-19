from __future__ import annotations

import os
from types import ModuleType

_STR_ENV_KEYS = (
    "REEJUDGE_REDIS_URL",
    "REEJUDGE_WORKER_API_KEY",
    "REEJUDGE_WORKER_HMAC_SECRET",
)

_INT_ENV_KEYS = (
    "REEJUDGE_MAX_PENDING_JOBS_PER_USER",
    "REEJUDGE_PENDING_SLOT_TTL_SECONDS",
    "REEJUDGE_MAX_SOURCE_BYTES",
    "REEJUDGE_MAX_CUSTOM_INPUT_BYTES",
    "REEJUDGE_MAX_OUTPUT_TRUNCATE_BYTES",
    "REEJUDGE_MAX_ZIP_ARCHIVE_BYTES",
    "REEJUDGE_MAX_ZIP_EXTRACTED_BYTES",
    "REEJUDGE_MAX_ZIP_FILES",
    "REEJUDGE_HMAC_MAX_SKEW_SECONDS",
    "REEJUDGE_CUSTOM_RUN_RETENTION_DAYS",
)

_FLOAT_ENV_KEYS = ("REEJUDGE_BROKER_TIMEOUT_SECONDS",)


def plugin_settings(settings: ModuleType) -> None:
    for key in _STR_ENV_KEYS:
        if value := os.environ.get(key):
            setattr(settings, key, value)
    for key in _INT_ENV_KEYS:
        if raw := os.environ.get(key):
            setattr(settings, key, int(raw))
    for key in _FLOAT_ENV_KEYS:
        if raw := os.environ.get(key):
            setattr(settings, key, float(raw))
