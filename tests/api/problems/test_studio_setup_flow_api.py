from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient
from web_fragments.fragment import Fragment
from webob import Request
from xblock.field_data import DictFieldData
from xblock.fields import ScopeIds
from xblock.test.tools import TestRuntime

from reejudge.edx_bridge.xblock import ReejudgeXBlock
from reejudge.modules.problems.models import ProblemConfig

User = get_user_model()
COURSE_ID = "course-v1:Polban+CS101+2026"


class _StudioRuntime(TestRuntime):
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


def _make_studio_xblock(
    usage_id: str = "block-v1:Polban+CS101+2026+type@reejudge+block@studio1",
) -> ReejudgeXBlock:
    field_data = DictFieldData({})
    runtime = _StudioRuntime(services={"field-data": field_data})
    scope_ids = ScopeIds(
        user_id="1",
        block_type="reejudge",
        def_id="def-studio1",
        usage_id=usage_id,
    )
    return ReejudgeXBlock(runtime, scope_ids=scope_ids)


def _make_zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.django_db
def test_is_setup_completed_lifecycle_across_config_attach_fork_and_bundle(
    tmp_path: Path,
) -> None:
    staff = User.objects.create_user(
        username="setup_flow_staff",
        email="setup@example.com",
        password="pw",
        is_staff=True,
    )
    client = APIClient()
    client.force_authenticate(user=staff)

    # 1. Freshly provisioned placement starts with is_setup_completed = False.
    p1 = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@fresh1",
        course_id=COURSE_ID,
        slug="fresh-1",
        title="Fresh 1",
    )
    assert p1.is_setup_completed is False

    cfg_resp = client.get(f"/api/reejudge/v1/admin/problems/{p1.id}/config/")
    assert cfg_resp.status_code == 200
    assert cfg_resp.data["is_setup_completed"] is False

    lookup_resp = client.get(
        "/api/reejudge/v1/problems/by-usage-key/",
        {"usage_key": p1.usage_key},
    )
    assert lookup_resp.status_code == 200
    assert lookup_resp.data["is_setup_completed"] is False

    dir_resp = client.get(f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/")
    assert dir_resp.status_code == 200
    assert dir_resp.data["results"][0]["is_setup_completed"] is False

    # 2. PATCH /config/ automatically marks is_setup_completed = True.
    patch_resp = client.patch(
        f"/api/reejudge/v1/admin/problems/{p1.id}/config/",
        {"title": "Configured Title", "max_score": 100.0},
        format="json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.data["is_setup_completed"] is True

    # 3. Attaching a fresh placement to a BankProblem marks is_setup_completed = True.
    p2 = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@fresh2",
        course_id=COURSE_ID,
        slug="fresh-2",
        title="Fresh 2",
    )
    assert p2.is_setup_completed is False
    attach_resp = client.post(
        f"/api/reejudge/v1/admin/problems/{p2.id}/attach-bank-problem/",
        {"bank_problem_id": p1.bank_problem_id},
        format="json",
    )
    assert attach_resp.status_code == 200
    assert attach_resp.data["is_setup_completed"] is True

    # 4. Forking a fresh placement marks is_setup_completed = True.
    p3 = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@fresh3",
        course_id=COURSE_ID,
        slug="fresh-3",
        title="Fresh 3",
    )
    assert p3.is_setup_completed is False
    fork_resp = client.post(
        f"/api/reejudge/v1/admin/problems/{p3.id}/fork-bank-problem/",
        {"title": "Forked 3"},
        format="json",
    )
    assert fork_resp.status_code == 200
    assert fork_resp.data["is_setup_completed"] is True

    # 5. Uploading a bundle to a fresh placement marks is_setup_completed = True.
    p4 = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@fresh4",
        course_id=COURSE_ID,
        slug="fresh-4",
        title="Fresh 4",
    )
    assert p4.is_setup_completed is False
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        zip_bytes = _make_zip_bytes({"t_1.in": b"1\n", "t_1.out": b"1\n"})
        up_resp = client.post(
            f"/api/reejudge/v1/admin/problems/{p4.id}/bundles/",
            {"file": SimpleUploadedFile("tc.zip", zip_bytes, content_type="application/zip")},
            format="multipart",
        )
        assert up_resp.status_code == 201
    p4.refresh_from_db()
    assert p4.is_setup_completed is True


@pytest.mark.django_db
def test_xblock_author_view_studio_view_and_update_studio_fields() -> None:
    block = _make_studio_xblock()

    with override_settings(LMS_ROOT_URL="https://oedx.aksavata.org"):
        author_frag = block.author_view()
        assert isinstance(author_frag, Fragment)
        assert 'data-view-mode="author"' in author_frag.body_html()
        assert 'data-lms-oj-base="https://oedx.aksavata.org/oj/"' in author_frag.body_html()
        assert '<script type="module"' not in author_frag.body_html()
        assert "/oj-assets/reejudge-studio.js" in author_frag.foot_html()
        assert "data-reejudge-studio-bundle" in author_frag.foot_html()
        assert 'typeof global.ReejudgeStudioInit === "function"' in author_frag.foot_html()
        assert "/oj-assets/reejudge-studio.css" in author_frag.head_html()
        assert author_frag.js_init_fn == "ReejudgeStudioInit"
        assert author_frag.json_init_args["view_mode"] == "author"
        assert author_frag.json_init_args["lms_oj_base"] == "https://oedx.aksavata.org/oj/"
        assert author_frag.json_init_args["update_fields_url"] == "/handler/update_studio_fields"

        studio_frag = block.studio_view()
        assert isinstance(studio_frag, Fragment)
        assert 'data-view-mode="studio"' in studio_frag.body_html()
        assert '<script type="module"' not in studio_frag.body_html()
        assert studio_frag.js_init_fn == "ReejudgeStudioInit"
        assert studio_frag.json_init_args["view_mode"] == "studio"

    # Fallback when LMS_ROOT_URL is not configured.
    with override_settings(LMS_ROOT_URL=""):
        fallback_frag = block.studio_view()
        assert fallback_frag.json_init_args["lms_oj_base"] == "/oj/"

    # update_studio_fields handler updates MongoDB modulestore fields.
    req = Request.blank("/handler/update_studio_fields", POST={})
    req.method = "POST"
    req.body = json.dumps(
        {
            "display_name": "Durasi Video",
            "problem_slug": "durasi-video",
            "weight": 150.0,
        }
    ).encode("utf-8")
    resp = block.handle("update_studio_fields", req)
    assert resp.status_code == 200
    body: dict[str, Any] = json.loads(resp.body.decode("utf-8"))
    assert body == {
        "display_name": "Durasi Video",
        "problem_slug": "durasi-video",
        "weight": 150.0,
    }
    assert block.display_name == "Durasi Video"
    assert block.problem_slug == "durasi-video"
    assert block.max_score() == 150.0

    # Invalid weight -> HTTP 400 canonical error envelope.
    bad_req = Request.blank("/handler/update_studio_fields", POST={})
    bad_req.method = "POST"
    bad_req.body = json.dumps({"weight": -10}).encode("utf-8")
    bad_resp = block.handle("update_studio_fields", bad_req)
    assert bad_resp.status_code == 400
    bad_body = json.loads(bad_resp.body.decode("utf-8"))
    assert bad_body["error"]["code"] == "INVALID_PAYLOAD"
