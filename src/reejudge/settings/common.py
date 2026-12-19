from __future__ import annotations

from types import ModuleType

from reejudge.core import constants


def plugin_settings(settings: ModuleType) -> None:
    defaults: dict[str, object] = {
        "REEJUDGE_REDIS_URL": constants.DEFAULT_REDIS_URL,
        "REEJUDGE_BROKER_TIMEOUT_SECONDS": constants.DEFAULT_BROKER_TIMEOUT_SECONDS,
        "REEJUDGE_MAX_PENDING_JOBS_PER_USER": constants.DEFAULT_MAX_PENDING_JOBS_PER_USER,
        "REEJUDGE_PENDING_SLOT_TTL_SECONDS": constants.DEFAULT_PENDING_SLOT_TTL_SECONDS,
        "REEJUDGE_MAX_SOURCE_BYTES": constants.DEFAULT_MAX_SOURCE_BYTES,
        "REEJUDGE_MAX_CUSTOM_INPUT_BYTES": constants.DEFAULT_MAX_CUSTOM_INPUT_BYTES,
        "REEJUDGE_MAX_OUTPUT_TRUNCATE_BYTES": constants.DEFAULT_MAX_OUTPUT_TRUNCATE_BYTES,
        "REEJUDGE_MAX_ZIP_ARCHIVE_BYTES": constants.DEFAULT_MAX_ZIP_ARCHIVE_BYTES,
        "REEJUDGE_MAX_ZIP_EXTRACTED_BYTES": constants.DEFAULT_MAX_ZIP_EXTRACTED_BYTES,
        "REEJUDGE_MAX_ZIP_FILES": constants.DEFAULT_MAX_ZIP_FILES,
        "REEJUDGE_WORKER_API_KEY": "",
        "REEJUDGE_WORKER_HMAC_SECRET": "",
        "REEJUDGE_HMAC_MAX_SKEW_SECONDS": constants.DEFAULT_HMAC_MAX_SKEW_SECONDS,
        "REEJUDGE_CUSTOM_RUN_RETENTION_DAYS": constants.DEFAULT_CUSTOM_RUN_RETENTION_DAYS,
    }
    for key, default_value in defaults.items():
        if not hasattr(settings, key):
            setattr(settings, key, default_value)
