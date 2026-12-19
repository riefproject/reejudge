from __future__ import annotations

from typing import Any

from django.apps import AppConfig

try:
    from edx_django_utils.plugins import PluginSettings, PluginURLs
    from openedx.core.djangoapps.plugins.constants import ProjectType, SettingsType

    _PLUGIN_APP_CONFIG: dict[str, Any] = {
        PluginURLs.CONFIG: {
            ProjectType.LMS: {
                PluginURLs.NAMESPACE: "reejudge",
                PluginURLs.REGEX: r"^",
                PluginURLs.RELATIVE_PATH: "urls",
            },
            ProjectType.CMS: {
                PluginURLs.NAMESPACE: "reejudge",
                PluginURLs.REGEX: r"^",
                PluginURLs.RELATIVE_PATH: "urls",
            },
        },
        PluginSettings.CONFIG: {
            ProjectType.LMS: {
                SettingsType.COMMON: {PluginSettings.RELATIVE_PATH: "settings.common"},
                SettingsType.PRODUCTION: {PluginSettings.RELATIVE_PATH: "settings.production"},
            },
            ProjectType.CMS: {
                SettingsType.COMMON: {PluginSettings.RELATIVE_PATH: "settings.common"},
                SettingsType.PRODUCTION: {PluginSettings.RELATIVE_PATH: "settings.production"},
            },
        },
    }
except ImportError:
    _PLUGIN_APP_CONFIG = {}


class ReejudgeConfig(AppConfig):
    name = "reejudge"
    verbose_name = "Reejudge Online Judge"
    default_auto_field = "django.db.models.BigAutoField"
    plugin_app = _PLUGIN_APP_CONFIG
