from __future__ import annotations

from types import ModuleType

import pytest
from django.apps import apps
from django.conf import settings
from rest_framework.test import APIClient

from reejudge.core import constants
from reejudge.settings.common import plugin_settings as apply_common_settings
from reejudge.settings.production import plugin_settings as apply_prod_settings


def test_reejudge_app_is_registered() -> None:
    app_config = apps.get_app_config("reejudge")
    assert app_config.name == "reejudge"


def test_plugin_settings_defaults_match_core_constants() -> None:
    assert settings.REEJUDGE_BROKER_TIMEOUT_SECONDS == constants.DEFAULT_BROKER_TIMEOUT_SECONDS
    assert (
        settings.REEJUDGE_MAX_PENDING_JOBS_PER_USER == constants.DEFAULT_MAX_PENDING_JOBS_PER_USER
    )
    assert settings.REEJUDGE_MAX_SOURCE_BYTES == constants.DEFAULT_MAX_SOURCE_BYTES
    assert settings.REEJUDGE_MAX_CUSTOM_INPUT_BYTES == constants.DEFAULT_MAX_CUSTOM_INPUT_BYTES
    assert settings.REEJUDGE_MAX_ZIP_ARCHIVE_BYTES == constants.DEFAULT_MAX_ZIP_ARCHIVE_BYTES
    assert settings.REEJUDGE_MAX_ZIP_EXTRACTED_BYTES == constants.DEFAULT_MAX_ZIP_EXTRACTED_BYTES
    assert settings.REEJUDGE_MAX_ZIP_FILES == constants.DEFAULT_MAX_ZIP_FILES


def test_production_settings_apply_typed_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    dummy_settings = ModuleType("dummy_settings")
    apply_common_settings(dummy_settings)

    monkeypatch.setenv("REEJUDGE_REDIS_URL", "rediss://oj_host:secret@redis.internal:6380/0")
    monkeypatch.setenv("REEJUDGE_MAX_PENDING_JOBS_PER_USER", "4")
    monkeypatch.setenv("REEJUDGE_BROKER_TIMEOUT_SECONDS", "1.5")

    apply_prod_settings(dummy_settings)

    assert dummy_settings.REEJUDGE_REDIS_URL == "rediss://oj_host:secret@redis.internal:6380/0"
    assert dummy_settings.REEJUDGE_MAX_PENDING_JOBS_PER_USER == 4
    assert dummy_settings.REEJUDGE_BROKER_TIMEOUT_SECONDS == 1.5


def test_openapi_schema_and_swagger_ui_endpoints_respond(api_client: APIClient) -> None:
    schema_resp = api_client.get("/api/reejudge/v1/schema/")
    assert schema_resp.status_code == 200
    schema_text = schema_resp.content.decode("utf-8")
    assert "Reejudge Online Judge API" in schema_text
    assert "Base DRF view scoping" not in schema_text

    docs_resp = api_client.get("/api/reejudge/v1/docs/")
    assert docs_resp.status_code == 200
