from __future__ import annotations

import importlib.resources
from pathlib import Path
from typing import Any

CONFIG_DEFAULTS: dict[str, Any] = {
    "REDIS_IMAGE": "redis:7.4-alpine",
    "REDIS_HOST": "reejudge-redis",
    "REDIS_PORT": 6379,
    "REDIS_MAXMEMORY": "50mb",
    "WORKER_IMAGE": "reejudge-worker:latest",
    "ENABLE_LOCAL_WORKER": False,
    "LOCAL_WORKER_CONCURRENCY": 1,
    "LOCAL_WORKER_BOX_ID_OFFSET": 0,
    "BROKER_TIMEOUT_SECONDS": 2.0,
    "MAX_PENDING_JOBS_PER_USER": 2,
    "PENDING_SLOT_TTL_SECONDS": 300,
    "HMAC_MAX_SKEW_SECONDS": 60,
    "CUSTOM_RUN_RETENTION_DAYS": 14,
    "CMS_SHARED_COOKIE_DOMAIN": "",
}

CONFIG_UNIQUE: dict[str, str] = {
    "REDIS_HOST_PASSWORD": "{{ 24|random_string }}",
    "REDIS_WORKER_PASSWORD": "{{ 24|random_string }}",
    "WORKER_API_KEY": "{{ 32|random_string }}",
    "WORKER_HMAC_SECRET": "{{ 48|random_string }}",
}


def get_template_root() -> Path:
    return Path(str(importlib.resources.files("tutorreejudge").joinpath("templates")))


def get_patches_dir() -> Path:
    return Path(str(importlib.resources.files("tutorreejudge").joinpath("patches")))


def load_patches() -> dict[str, str]:
    patches_dir = get_patches_dir()
    loaded: dict[str, str] = {}
    if not patches_dir.exists():
        return loaded
    for patch_file in sorted(patches_dir.iterdir()):
        if patch_file.is_file():
            loaded[patch_file.name] = patch_file.read_text(encoding="utf-8")
    return loaded


def register_tutor_hooks() -> bool:
    """Register Tutor v1 hooks when tutor is installed in the host environment."""
    try:
        from tutor import hooks  # type: ignore[import-not-found]
    except ImportError:
        return False

    hooks.Filters.CONFIG_DEFAULTS.add_items(
        [(f"REEJUDGE_{key}", value) for key, value in CONFIG_DEFAULTS.items()]
    )
    hooks.Filters.CONFIG_UNIQUE.add_items(
        [(f"REEJUDGE_{key}", value) for key, value in CONFIG_UNIQUE.items()]
    )
    hooks.Filters.ENV_TEMPLATE_ROOTS.add_item(str(get_template_root()))
    hooks.Filters.ENV_TEMPLATE_TARGETS.add_items([("reejudge/apps", "plugins")])

    for patch_name, patch_content in load_patches().items():
        hooks.Filters.ENV_PATCHES.add_item((patch_name, patch_content))
    return True


register_tutor_hooks()
