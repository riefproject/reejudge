from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

PLUGIN_PATH = Path(__file__).resolve().parents[3] / "tutor_plugin" / "tutorreejudge" / "plugin.py"


def _load_plugin_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("tutorreejudge_plugin_test", PLUGIN_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cms_production_cookie_patch_is_registered_and_guarded() -> None:
    plugin = _load_plugin_module()
    assert plugin.CONFIG_DEFAULTS["CMS_SHARED_COOKIE_DOMAIN"] == ""

    patches_dir = PLUGIN_PATH.parent / "patches"
    patch_file = patches_dir / "openedx-cms-production-settings"
    assert patch_file.is_file()
    content = patch_file.read_text(encoding="utf-8")
    assert "{% if REEJUDGE_CMS_SHARED_COOKIE_DOMAIN %}" in content
    assert 'SESSION_COOKIE_DOMAIN = "{{ REEJUDGE_CMS_SHARED_COOKIE_DOMAIN }}"' in content
    assert 'CSRF_COOKIE_DOMAIN = "{{ REEJUDGE_CMS_SHARED_COOKIE_DOMAIN }}"' in content
