from __future__ import annotations

import ast
import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from web_fragments.fragment import Fragment
from webob import Request
from xblock.field_data import DictFieldData
from xblock.fields import ScopeIds
from xblock.scorable import Score
from xblock.test.tools import TestRuntime

from reejudge.core.errors.exceptions import (
    MaxAttemptsExceededError,
    MaxPendingJobsExceededError,
    NoActiveTestcaseBundleError,
    PermissionDeniedError,
)
from reejudge.core.helpers.time_helper import utc_now
from reejudge.edx_bridge.grade_publisher import OpenEdxGradePublisher
from reejudge.edx_bridge.tabs import OnlineJudgeAdminTab, OnlineJudgeTab
from reejudge.edx_bridge.xblock import ReejudgeXBlock, SafeScoreField
from reejudge.modules.grading.dtos import GradePublishPayloadDTO
from reejudge.modules.submissions.dtos import SubmitCodeInputDTO, SubmitCodeOutputDTO

REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class _StubUser:
    id: int
    is_authenticated: bool = True
    is_staff: bool = False
    is_superuser: bool = False
    is_enrolled: bool = True


@dataclass
class _StubCourse:
    id: str


class _StubXBlockUser:
    def __init__(self, user_id: int) -> None:
        self.opt_attrs = {"edx-platform.user_id": user_id}


class _StubUserService:
    def __init__(self, user_id: int) -> None:
        self._user_id = user_id

    def get_current_user(self) -> _StubXBlockUser:
        return _StubXBlockUser(self._user_id)


class _StubSubmissionService:
    def __init__(self, *, error_to_raise: Exception | None = None) -> None:
        self.error_to_raise = error_to_raise
        self.calls: list[SubmitCodeInputDTO] = []

    def submit_code(self, dto: SubmitCodeInputDTO) -> SubmitCodeOutputDTO:
        self.calls.append(dto)
        if self.error_to_raise is not None:
            raise self.error_to_raise
        return SubmitCodeOutputDTO(
            submission_id=101,
            grading_run_id=202,
            job_id="job-xb-1",
            status="QUEUED",
            is_late=False,
            submitted_at=utc_now(),
        )


class _StubRuntime(TestRuntime):
    def handler_url(
        self,
        block: object,
        handler_name: str,
        suffix: str = "",
        query: str = "",
        thirdparty: bool = False,
    ) -> str:
        del block, suffix, query, thirdparty
        return f"/handler/{handler_name}"


def _make_xblock(
    *,
    user_id: int | None = 42,
    usage_id: str = "block-v1:Polban+CS101+2026+type@reejudge+block@p1",
) -> tuple[ReejudgeXBlock, DictFieldData]:
    field_data = DictFieldData({})
    services: dict[str, Any] = {"field-data": field_data}
    if user_id is not None:
        services["user"] = _StubUserService(user_id)
    runtime = _StubRuntime(services=services)
    scope_ids = ScopeIds(
        user_id=str(user_id) if user_id is not None else "anonymous",
        block_type="reejudge",
        def_id="def-p1",
        usage_id=usage_id,
    )
    block = ReejudgeXBlock(runtime, scope_ids=scope_ids)
    return block, field_data


def test_safe_score_field_serializes_score_and_none() -> None:
    field = SafeScoreField()
    score = Score(raw_earned=80.0, raw_possible=100.0)
    serialized = field.to_json(score)
    assert serialized == {"raw_earned": 80.0, "raw_possible": 100.0}
    assert json.loads(json.dumps(serialized)) == serialized
    assert field.to_json(None) is None
    assert field.from_json(serialized) == score


@pytest.mark.django_db
def test_xblock_satisfies_v6_2_scorable_completable_and_view_contracts() -> None:
    assert ReejudgeXBlock.has_score is True
    assert "__init__" not in ReejudgeXBlock.__dict__

    block, field_data = _make_xblock(user_id=42)
    assert block.service_declaration("i18n") == "want"
    assert block.service_declaration("user") == "want"

    for field_name in ("display_name", "problem_slug", "weight", "raw_score", "has_submitted"):
        field_obj = block.fields[field_name]
        assert field_obj.enforce_type == field_obj.from_json

    assert block.has_submitted_answer() is False
    assert block.get_score() is None
    assert block.max_score() == 100.0
    assert block.calculate_score() == Score(0.0, 100.0)

    block.set_score(Score(85.0, 100.0))
    block.save()
    assert block.has_submitted_answer() is True
    assert block.get_score() == Score(85.0, 100.0)
    assert block.calculate_score() == Score(85.0, 100.0)
    assert field_data.get(block, "raw_score") == {"raw_earned": 85.0, "raw_possible": 100.0}

    student_frag = block.student_view()
    assert isinstance(student_frag, Fragment)
    assert "reejudge-xblock-shell" in student_frag.body_html()
    assert "/oj-assets/reejudge-xblock.js" in student_frag.body_html()
    assert "/oj-assets/reejudge-xblock.css" in student_frag.head_html()
    assert 'data-app-base="/oj/"' in student_frag.body_html()
    assert student_frag.js_init_fn == "ReejudgeXBlockInit"
    assert isinstance(student_frag.json_init_args["problem_id"], int)
    assert "plugin.resize" in student_frag.foot_html()

    public_frag = block.public_view()
    assert isinstance(public_frag, Fragment)
    assert "reejudge-public-view" in public_frag.body_html()


@pytest.mark.django_db
def test_submit_code_handler_returns_202_and_canonical_error_envelopes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    block, _ = _make_xblock(user_id=42)
    stub_service = _StubSubmissionService()
    monkeypatch.setattr(block, "_get_submission_service", lambda: stub_service)

    ok_req = Request.blank("/handler/submit_code", POST={})
    ok_req.method = "POST"
    ok_req.body = json.dumps({"language": "CPP20", "source_code": "int main(){}"}).encode("utf-8")
    ok_resp = block.handle("submit_code", ok_req)

    assert ok_resp.status_code == 202
    payload = json.loads(ok_resp.body.decode("utf-8"))
    assert payload["submission_id"] == 101
    assert payload["job_id"] == "job-xb-1"
    assert block.has_submitted_answer() is True

    # Missing required field -> HTTP 400 canonical envelope.
    bad_req = Request.blank("/handler/submit_code", POST={})
    bad_req.method = "POST"
    bad_req.body = json.dumps({"language": "CPP20"}).encode("utf-8")
    bad_resp = block.handle("submit_code", bad_req)
    assert bad_resp.status_code == 400
    bad_body = json.loads(bad_resp.body.decode("utf-8"))
    assert bad_body["error"]["code"] == "INVALID_PAYLOAD"

    # Domain errors map cleanly to 403 / 409 / 429 canonical envelopes.
    error_cases = [
        (PermissionDeniedError("Denied"), 403, "PERMISSION_DENIED"),
        (MaxAttemptsExceededError("Limit reached"), 403, "MAX_ATTEMPTS_EXCEEDED"),
        (NoActiveTestcaseBundleError("No bundle"), 409, "NO_ACTIVE_TESTCASE_BUNDLE"),
        (MaxPendingJobsExceededError("Too many jobs"), 429, "MAX_PENDING_JOBS_EXCEEDED"),
    ]
    for exc, expected_status, expected_code in error_cases:
        monkeypatch.setattr(
            block,
            "_get_submission_service",
            lambda e=exc: _StubSubmissionService(error_to_raise=e),
        )
        req = Request.blank("/handler/submit_code", POST={})
        req.method = "POST"
        req.body = json.dumps({"language": "CPP20", "source_code": "int main(){}"}).encode("utf-8")
        resp = block.handle("submit_code", req)
        assert resp.status_code == expected_status
        body = json.loads(resp.body.decode("utf-8"))
        assert body["error"]["code"] == expected_code
        assert "message" in body["error"]
        assert "details" in body["error"]


def test_course_tabs_enforce_rbac_and_render_fragments() -> None:
    course = _StubCourse(id="course-v1:Polban+CS101+2026")
    anon = _StubUser(id=0, is_authenticated=False, is_enrolled=False)
    student = _StubUser(id=10, is_authenticated=True, is_staff=False, is_enrolled=True)
    staff = _StubUser(id=1, is_authenticated=True, is_staff=True, is_enrolled=False)

    assert OnlineJudgeAdminTab.is_enabled(course, anon) is False
    assert OnlineJudgeAdminTab.is_enabled(course, student) is False
    assert OnlineJudgeAdminTab.is_enabled(course, staff) is True

    assert OnlineJudgeTab.is_enabled(course, anon) is False
    assert OnlineJudgeTab.is_enabled(course, student) is True
    assert OnlineJudgeTab.is_enabled(course, staff) is True

    admin_tab = OnlineJudgeAdminTab()
    learner_tab = OnlineJudgeTab()
    assert admin_tab.link_func(course, None) == (
        "/oj/admin/courses/course-v1:Polban+CS101+2026/submissions"
    )
    assert learner_tab.link_func(course, None) == (
        "/oj/courses/course-v1:Polban+CS101+2026/submissions"
    )

    admin_frag = admin_tab.render_to_fragment(request=object(), course=course)
    learner_frag = learner_tab.render_to_fragment(request=object(), course=course)
    assert isinstance(admin_frag, Fragment)
    assert isinstance(learner_frag, Fragment)
    assert "reejudge_admin" in admin_frag.body_html()
    assert "course-v1:Polban+CS101+2026" in learner_frag.body_html()


def test_open_edx_grade_publisher_sends_score_published_with_only_if_higher_false() -> None:
    sent_signals: list[dict[str, Any]] = []
    sent_completions: list[tuple[int, str, str]] = []
    fake_user = _StubUser(id=42)

    class _FakeBlock:
        def __init__(self) -> None:
            self.saved = False

        def save(self) -> None:
            self.saved = True

    fake_block = _FakeBlock()

    publisher = OpenEdxGradePublisher(
        user_loader=lambda uid: fake_user,
        block_loader=lambda uk, u: fake_block,
        score_signal_sender=lambda **kw: sent_signals.append(kw),
        completion_emitter=lambda uid, cid, uk: sent_completions.append((uid, cid, uk)),
    )
    payload = GradePublishPayloadDTO(
        user_id=42,
        course_id="course-v1:Polban+CS101+2026",
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@p1",
        raw_earned=75.0,
        raw_possible=100.0,
        only_if_higher=False,
        event_transaction_id="reejudge:10:75.000000",
    )
    publisher.publish_score(payload)
    publisher.emit_completion(42, payload.course_id, payload.usage_key)

    assert len(sent_signals) == 1
    assert sent_signals[0]["block"] is fake_block
    assert fake_block.saved is True
    assert sent_signals[0]["user"] is fake_user
    assert sent_signals[0]["raw_earned"] == 75.0
    assert sent_signals[0]["raw_possible"] == 100.0
    assert sent_signals[0]["only_if_higher"] is False
    assert sent_signals[0]["event_transaction_type"] == "reejudge.grade.updated"
    assert sent_completions == [(42, payload.course_id, payload.usage_key)]


def test_default_load_block_handles_inplace_bind_for_student(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from reejudge.edx_bridge.grade_publisher import _default_load_block

    class _FakeUsageKey:
        def __init__(self, raw: str) -> None:
            self.raw = raw
            self.course_key = "course-v1:Polban+CS101+2026"

        @classmethod
        def from_string(cls, raw: str) -> _FakeUsageKey:
            return cls(raw)

    class _FakeInPlaceBlock:
        def __init__(self) -> None:
            self.bound_user_id: object = None

        def bind_for_student(self, user_id: object) -> None:
            self.bound_user_id = user_id
            return None

    fake_block = _FakeInPlaceBlock()

    class _FakeStore:
        def get_item(self, parsed_key: object) -> _FakeInPlaceBlock:
            del parsed_key
            return fake_block

    opaque_mod = types.ModuleType("opaque_keys")
    opaque_edx_mod = types.ModuleType("opaque_keys.edx")
    opaque_keys_mod = types.ModuleType("opaque_keys.edx.keys")
    opaque_keys_mod.UsageKey = _FakeUsageKey  # type: ignore[attr-defined]

    xmodule_mod = types.ModuleType("xmodule")
    xmodule_ms_mod = types.ModuleType("xmodule.modulestore")
    xmodule_dj_mod = types.ModuleType("xmodule.modulestore.django")
    xmodule_dj_mod.modulestore = lambda: _FakeStore()  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "opaque_keys", opaque_mod)
    monkeypatch.setitem(sys.modules, "opaque_keys.edx", opaque_edx_mod)
    monkeypatch.setitem(sys.modules, "opaque_keys.edx.keys", opaque_keys_mod)
    monkeypatch.setitem(sys.modules, "xmodule", xmodule_mod)
    monkeypatch.setitem(sys.modules, "xmodule.modulestore", xmodule_ms_mod)
    monkeypatch.setitem(sys.modules, "xmodule.modulestore.django", xmodule_dj_mod)

    loaded = _default_load_block(
        "block-v1:Polban+CS101+2026+type@reejudge+block@p1",
        _StubUser(id=42),
    )
    assert loaded is fake_block
    assert fake_block.bound_user_id == 42


def test_default_emit_completion_calls_submit_completion_without_course_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from reejudge.edx_bridge import grade_publisher

    calls: list[dict[str, object]] = []

    class _FakeUsageKey:
        def __init__(self, raw: str) -> None:
            self.raw = raw

        @classmethod
        def from_string(cls, raw: str) -> _FakeUsageKey:
            return cls(raw)

    class _FakeManager:
        def submit_completion(self, **kwargs: object) -> None:
            assert "course_key" not in kwargs
            calls.append(kwargs)

    class _FakeBlockCompletion:
        objects = _FakeManager()

    completion_mod = types.ModuleType("completion")
    completion_models_mod = types.ModuleType("completion.models")
    completion_models_mod.BlockCompletion = _FakeBlockCompletion  # type: ignore[attr-defined]

    opaque_mod = types.ModuleType("opaque_keys")
    opaque_edx_mod = types.ModuleType("opaque_keys.edx")
    opaque_keys_mod = types.ModuleType("opaque_keys.edx.keys")
    opaque_keys_mod.UsageKey = _FakeUsageKey  # type: ignore[attr-defined]

    fake_user = _StubUser(id=42)
    monkeypatch.setattr(grade_publisher, "_default_load_user", lambda uid: fake_user)
    monkeypatch.setitem(sys.modules, "completion", completion_mod)
    monkeypatch.setitem(sys.modules, "completion.models", completion_models_mod)
    monkeypatch.setitem(sys.modules, "opaque_keys", opaque_mod)
    monkeypatch.setitem(sys.modules, "opaque_keys.edx", opaque_edx_mod)
    monkeypatch.setitem(sys.modules, "opaque_keys.edx.keys", opaque_keys_mod)

    grade_publisher._default_emit_completion(
        42,
        "course-v1:Polban+CS101+2026",
        "block-v1:Polban+CS101+2026+type@reejudge+block@p1",
    )
    assert len(calls) == 1
    assert calls[0]["user"] is fake_user
    assert calls[0]["block_key"].raw == "block-v1:Polban+CS101+2026+type@reejudge+block@p1"
    assert calls[0]["completion"] == 1.0


def test_default_load_block_raises_target_not_found_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from reejudge.edx_bridge.grade_publisher import _default_load_block
    from reejudge.modules.grading.interfaces import GradeSyncTargetNotFoundError

    class _FakeUsageKey:
        def __init__(self, raw: str) -> None:
            self.raw = raw
            self.course_key = "course-v1:Polban+CS101+2026"

        @classmethod
        def from_string(cls, raw: str) -> _FakeUsageKey:
            return cls(raw)

    class _MissingStore:
        def get_item(self, parsed_key: object) -> None:
            del parsed_key
            return None

    opaque_mod = types.ModuleType("opaque_keys")
    opaque_edx_mod = types.ModuleType("opaque_keys.edx")
    opaque_keys_mod = types.ModuleType("opaque_keys.edx.keys")
    opaque_keys_mod.UsageKey = _FakeUsageKey  # type: ignore[attr-defined]

    xmodule_mod = types.ModuleType("xmodule")
    xmodule_ms_mod = types.ModuleType("xmodule.modulestore")
    xmodule_dj_mod = types.ModuleType("xmodule.modulestore.django")
    xmodule_dj_mod.modulestore = lambda: _MissingStore()  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "opaque_keys", opaque_mod)
    monkeypatch.setitem(sys.modules, "opaque_keys.edx", opaque_edx_mod)
    monkeypatch.setitem(sys.modules, "opaque_keys.edx.keys", opaque_keys_mod)
    monkeypatch.setitem(sys.modules, "xmodule", xmodule_mod)
    monkeypatch.setitem(sys.modules, "xmodule.modulestore", xmodule_ms_mod)
    monkeypatch.setitem(sys.modules, "xmodule.modulestore.django", xmodule_dj_mod)

    with pytest.raises(GradeSyncTargetNotFoundError):
        _default_load_block(
            "block-v1:Polban+CS101+2026+type@reejudge+block@deleted",
            _StubUser(id=42),
        )


def test_tutor_plugin_loads_patches_and_acl_has_no_comment_lines() -> None:
    plugin_path = REPO_ROOT / "tutor_plugin" / "tutorreejudge" / "plugin.py"
    spec = importlib.util.spec_from_file_location("tutorreejudge_plugin_test", plugin_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.CONFIG_DEFAULTS["ENABLE_LOCAL_WORKER"] is False
    assert module.CONFIG_DEFAULTS["LOCAL_WORKER_CONCURRENCY"] == 1
    assert "WORKER_HMAC_SECRET" in module.CONFIG_UNIQUE

    patches_dir = REPO_ROOT / "tutor_plugin" / "tutorreejudge" / "patches"
    expected_patches = {
        "caddyfile-cms",
        "caddyfile-lms",
        "local-docker-compose-services",
        "openedx-cms-common-settings",
        "openedx-lms-common-settings",
    }
    assert expected_patches.issubset({p.name for p in patches_dir.iterdir() if p.is_file()})

    services_patch = (patches_dir / "local-docker-compose-services").read_text(encoding="utf-8")
    lms_settings_patch = (patches_dir / "openedx-lms-common-settings").read_text(encoding="utf-8")
    caddy_patch = (patches_dir / "caddyfile-lms").read_text(encoding="utf-8")
    caddy_cms_patch = (patches_dir / "caddyfile-cms").read_text(encoding="utf-8")
    assert "handle_path /oj-assets/*" in caddy_patch
    assert "handle_path /oj/*" in caddy_patch
    assert "handle_path /oj-assets/*" in caddy_cms_patch
    assert "/reejudge-studio.js" in caddy_cms_patch
    assert services_patch.startswith("reejudge-redis:\n")
    assert "../plugins/reejudge/apps/redis/users.acl:" in services_patch
    assert "../../data/reejudge-redis:/data" in services_patch
    assert "DJANGO_SETTINGS_MODULE: lms.envs.tutor.production" in services_patch
    assert (
        'REST_FRAMEWORK["DEFAULT_SCHEMA_CLASS"] = "drf_spectacular.openapi.AutoSchema"'
        in lms_settings_patch
    )

    acl_text = (
        REPO_ROOT
        / "tutor_plugin"
        / "tutorreejudge"
        / "templates"
        / "reejudge"
        / "apps"
        / "redis"
        / "users.acl"
    ).read_text(encoding="utf-8")
    for line in acl_text.splitlines():
        stripped = line.strip()
        if stripped:
            assert stripped.startswith("user "), f"Invalid Redis 7 ACL line: {line}"


def test_no_deprecated_xblock_fragment_or_pkg_resources_imports() -> None:
    src_root = REPO_ROOT / "src" / "reejudge"
    for py_file in sorted(src_root.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "pkg_resources", f"{py_file} imports pkg_resources"
                    assert alias.name != "xblock.fragment", f"{py_file} imports xblock.fragment"
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert not node.module.startswith("pkg_resources"), (
                    f"{py_file} imports pkg_resources"
                )
                assert not node.module.startswith("xblock.fragment"), (
                    f"{py_file} imports xblock.fragment"
                )
