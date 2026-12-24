from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import JobKind, JobPriority
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.bundles.services.manifest_plan_adapter import BundleManifestPlanAdapter
from reejudge.modules.problems.controllers.problem_config_controller import (
    AdminProblemConfigController,
)
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.problems.services import ProblemConfigService


def _make_zip_upload(files: dict[str, bytes], name: str = "bundle.zip") -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, content in files.items():
            zf.writestr(fname, content)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="application/zip")


@pytest.mark.django_db
def test_p0_p3_grading_plan_patch_auto_populate_and_scorer_verify(
    tmp_path: Path,
    settings: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings.MEDIA_ROOT = str(tmp_path)  # type: ignore[attr-defined]
    User = get_user_model()
    staff = User.objects.create_user(username="parity_staff", password="pw", is_staff=True)
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@parity1",
        course_id="course-v1:Org+CS101+2026",
        slug="parity",
    )

    broker = InMemoryStreamsBroker()
    original_init = AdminProblemConfigController.__init__

    def _patched_init(self: AdminProblemConfigController, **kwargs: object) -> None:
        adapter = BundleManifestPlanAdapter(bundle_service=BundleService(broker=broker))
        kwargs["service"] = ProblemConfigService(manifest_port=adapter)
        original_init(self, **kwargs)

    monkeypatch.setattr(AdminProblemConfigController, "__init__", _patched_init)

    client = APIClient()
    client.force_authenticate(user=staff)

    # 1. GET config before any bundle -> empty plan defaults
    cfg_url = f"/api/reejudge/v1/admin/problems/{problem.id}/config/"
    initial = client.get(cfg_url)
    assert initial.status_code == 200
    assert initial.json()["test_data"] == []
    assert initial.json()["subtask_points"] == []
    assert initial.json()["custom_scorer_file"] == ""
    assert initial.json()["communicator_file"] == ""

    # 2. Upload initial subtask ZIP + custom helper
    bundle_url = f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/"
    uploaded = client.post(
        bundle_url,
        {
            "file": _make_zip_upload(
                {
                    "p_sample_1.in": b"1 2\n",
                    "p_sample_1.out": b"3\n",
                    "p_1_1.in": b"2 3\n",
                    "p_1_1.out": b"5\n",
                    "p_2_1.in": b"4 5\n",
                    "p_2_1.out": b"9\n",
                    "helpers/alt_scorer.py": b"print('AC')\n",
                }
            ),
            "subtask_points": '{"1": 30, "2": 70}',
        },
        format="multipart",
    )
    assert uploaded.status_code == 201
    initial_bundle_id = uploaded.json()["id"]

    # 3. GET config returns extracted grading plan from active bundle
    fetched = client.get(cfg_url).json()
    assert fetched["subtask_points"] == [30.0, 70.0]
    assert [g["id"] for g in fetched["test_data"]] == [0, 1, 2]
    assert fetched["custom_scorer_file"] == ""

    # 4. Auto-populate proposes IOI subtask structure & ICPC collapsed structure without persisting
    auto_url = f"/api/reejudge/v1/admin/problems/{problem.id}/config/auto-populate/"
    auto_ioi = client.post(auto_url, {"scoring_style": "IOI"}, format="json")
    assert auto_ioi.status_code == 200
    assert auto_ioi.json()["test_data"][0]["test_cases"][0]["subtask_ids"] == [0, 1, 2]

    auto_icpc = client.post(auto_url, {"scoring_style": "ICPC"}, format="json")
    assert auto_icpc.status_code == 200
    assert [g["id"] for g in auto_icpc.json()["test_data"]] == [0, -1]
    assert auto_icpc.json()["subtask_points"] == []

    # 5. PATCH updates subtask_points & sample subtask assignment -> new active bundle
    patched = client.patch(
        cfg_url,
        {
            "subtask_points": [40, 60],
            "test_data": [
                {
                    "id": 0,
                    "test_cases": [
                        {
                            "input": "p_sample_1.in",
                            "output": "p_sample_1.out",
                            "subtask_ids": [0, 1, 2],
                        }
                    ],
                },
                {
                    "id": 1,
                    "test_cases": [
                        {"input": "p_1_1.in", "output": "p_1_1.out", "subtask_ids": [1]}
                    ],
                },
                {
                    "id": 2,
                    "test_cases": [
                        {"input": "p_2_1.in", "output": "p_2_1.out", "subtask_ids": [2]}
                    ],
                },
            ],
        },
        format="json",
    )
    assert patched.status_code == 200
    patched_data = patched.json()
    assert patched_data["active_bundle_id"] != initial_bundle_id
    assert patched_data["subtask_points"] == [40.0, 60.0]
    assert patched_data["test_data"][0]["test_cases"][0]["subtask_ids"] == [0, 1, 2]
    assert patched_data["time_limit_ms"] == 2000  # untouched by PATCH

    # 6. Missing referenced file fails cleanly with INVALID_PAYLOAD
    bad_ref = client.patch(
        cfg_url,
        {
            "test_data": [
                {
                    "id": 1,
                    "test_cases": [
                        {"input": "missing.in", "output": "p_1_1.out", "subtask_ids": [1]}
                    ],
                }
            ]
        },
        format="json",
    )
    assert bad_ref.status_code == 400
    assert bad_ref.json()["error"]["code"] == "INVALID_PAYLOAD"
    assert "missing.in" in bad_ref.json()["error"]["details"]["missing_files"]

    # 7. Selecting custom_scorer_file sets checker_type=CUSTOM_SCORER and enqueues VERIFY_CHECKER
    with_scorer = client.patch(
        cfg_url,
        {"custom_scorer_file": "helpers/alt_scorer.py"},
        format="json",
    )
    assert with_scorer.status_code == 200
    assert with_scorer.json()["checker_type"] == "CUSTOM_SCORER"
    assert with_scorer.json()["custom_scorer_file"] == "helpers/alt_scorer.py"
    assert len(broker.jobs) == 1
    priority, _, payload = broker.jobs[0]
    assert priority == JobPriority.HIGH
    assert payload["job_kind"] == JobKind.VERIFY_CHECKER.value
    assert payload["language"] == "PY312"


@pytest.mark.django_db
def test_p1_bulk_delete_and_p2_scoped_zip_merge(
    tmp_path: Path,
    settings: object,
) -> None:
    settings.MEDIA_ROOT = str(tmp_path)  # type: ignore[attr-defined]
    User = get_user_model()
    staff = User.objects.create_user(username="scope_staff", password="pw", is_staff=True)
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@scope1",
        course_id="course-v1:Org+CS101+2026",
        slug="scope-test",
    )

    client = APIClient()
    client.force_authenticate(user=staff)
    bundle_url = f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/"

    # Upload initial test data ZIP
    r1 = client.post(
        bundle_url,
        {"file": _make_zip_upload({"p_1.in": b"1 2\n", "p_1.out": b"3\n"})},
        format="multipart",
    )
    assert r1.status_code == 201
    b1_id = r1.json()["id"]

    # P2: Merge helpers ZIP without erasing test data
    r2 = client.post(
        bundle_url,
        {
            "file": _make_zip_upload(
                {"helpers/notes.txt": b"readme\n", "helpers/util.h": b"// h\n"}
            ),
            "merge_scope": "helpers",
        },
        format="multipart",
    )
    assert r2.status_code == 201
    b2_id = r2.json()["id"]
    assert b2_id != b1_id

    files_after_merge = {
        item["path"] for item in client.get(f"{bundle_url}{b2_id}/files/").json()["files"]
    }
    assert {"p_1.in", "p_1.out", "helpers/notes.txt", "helpers/util.h"}.issubset(files_after_merge)

    # P1: Bulk delete helpers scope in 1 bundle version while preserving test data
    del_helpers = client.delete(f"{bundle_url}{b2_id}/files/?scope=helpers")
    assert del_helpers.status_code == 200
    b3_id = del_helpers.json()["id"]
    files_after_del = {
        item["path"] for item in client.get(f"{bundle_url}{b3_id}/files/").json()["files"]
    }
    assert "p_1.in" in files_after_del and "p_1.out" in files_after_del
    assert "helpers/notes.txt" not in files_after_del
    assert "helpers/util.h" not in files_after_del
    assert "manifest.json" in files_after_del

    # P1: Bulk delete test_data scope creates draft (FAILED) preserving previous active bundle
    del_td = client.delete(f"{bundle_url}{b3_id}/files/?scope=test_data")
    assert del_td.status_code == 202
    assert del_td.json()["verification_status"] == "FAILED"
    assert del_td.json()["is_active"] is False

    # Passing both path and scope returns 400
    invalid_del = client.delete(f"{bundle_url}{b3_id}/files/?path=p_1.in&scope=all")
    assert invalid_del.status_code == 400
