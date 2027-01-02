from __future__ import annotations

from typing import Any

from django.apps import AppConfig

try:
    from edx_django_utils.plugins import PluginSettings, PluginURLs
    from openedx.core.djangoapps.plugins.constants import ProjectType, SettingsType

    _HAS_OPENEDX_HOST = True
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
    _HAS_OPENEDX_HOST = False
    _PLUGIN_APP_CONFIG = {}


class ReejudgeConfig(AppConfig):
    name = "reejudge"
    verbose_name = "Reejudge Online Judge"
    default_auto_field = "django.db.models.BigAutoField"
    plugin_app = _PLUGIN_APP_CONFIG

    def ready(self) -> None:
        from reejudge.core.contest_registry import register_contest_context_resolver
        from reejudge.core.host_registry import (
            register_course_access_adapter,
            register_user_identity_adapter,
        )
        from reejudge.edx_bridge.subsection_sync_signals import connect_subsection_sync_signals
        from reejudge.edx_bridge.subsection_sync_store import OpenEdxSubsectionSyncStore
        from reejudge.modules.contests.interfaces import register_subsection_sync_store
        from reejudge.modules.contests.repositories import ContestDeadlineResolver

        register_contest_context_resolver(ContestDeadlineResolver())
        if _HAS_OPENEDX_HOST:
            from reejudge.edx_bridge.access_adapter import OpenEdxCourseAccessAdapter
            from reejudge.edx_bridge.identity_adapter import OpenEdxUserIdentityAdapter

            register_course_access_adapter(OpenEdxCourseAccessAdapter())
            register_user_identity_adapter(OpenEdxUserIdentityAdapter())
        register_subsection_sync_store(OpenEdxSubsectionSyncStore())
        connect_subsection_sync_signals()
