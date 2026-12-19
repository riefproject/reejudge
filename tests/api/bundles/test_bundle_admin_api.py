from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from reejudge.modules.problems.models import ProblemConfig

User = get_user_model()


def _make_zip_upload(entries: dict[str, bytes], filename: str = "bundle.zip") -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return SimpleUploadedFile(filename, buf.getvalue(), content_type="application/zip")


def _create_problem(suffix: str = "1") -> ProblemConfig:
    return ProblemConfig.objects.create(
        usage_key=f"block-v1:Polban+CS101+2026+type@reejudge+block@bundle_{suffix}",
        course_id="course-v1:Polban+CS101+2026",
        slug=f"prob-{suffix}",
    )


@pytest.mark.django_db
def test_admin_bundle_upload_rbac_success_and_errors(
    tmp_path: Path,
    settings: object,
) -> None:
    settings.STORAGES = {  # type: ignore[attr-defined]
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(tmp_path)},
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
    problem = _create_problem("admin")
    learner = User.objects.create_user(username="bundle_learner", password="secret")
    staff = User.objects.create_user(username="bundle_staff", password="secret", is_staff=True)
    url = f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/"

    client = APIClient()

    # Learner cannot upload bundles.
    client.force_authenticate(user=learner)
    forbidden = client.post(
        url,
        {"file": _make_zip_upload({"p_1.in": b"1\n", "p_1.out": b"1\n"})},
        format="multipart",
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "PERMISSION_DENIED"
    assert "manifest_json" not in forbidden.json()

    # Staff uploads valid subtask ZIP -> 201 READY.
    client.force_authenticate(user=staff)
    valid_zip = _make_zip_upload(
        {
            "testdata/p_sample_1.in": b"1 2\n",
            "testdata/p_sample_1.out": b"3\n",
            "testdata/p_1_1.in": b"5 7\n",
            "testdata/p_1_1.out": b"12\n",
            "testdata/p_2_1.in": b"100 200\n",
            "testdata/p_2_1.out": b"300\n",
        }
    )
    created = client.post(
        url,
        {"file": valid_zip, "subtask_points": '{"1": 30, "2": 70}'},
        format="multipart",
    )
    assert created.status_code == 201
    body = created.json()
    assert body["verification_status"] == "READY"
    assert body["is_active"] is True
    assert len(body["sha256"]) == 64
    assert body["manifest_json"]["subtasks"] == [
        {"id": 1, "points": 30.0},
        {"id": 2, "points": 70.0},
    ]

    # Staff uploads bundle with custom scorer -> 202 VERIFYING.
    scorer_zip = _make_zip_upload(
        {
            "p_1.in": b"1\n",
            "p_1.out": b"1\n",
            "helpers/scorer.cpp": b"int main() { return 0; }\n",
        }
    )
    verifying = client.post(url, {"file": scorer_zip}, format="multipart")
    assert verifying.status_code == 202
    assert verifying.json()["verification_status"] == "VERIFYING"
    assert verifying.json()["is_active"] is False

    # Zip Slip rejected with 400 INVALID_ZIP_ARCHIVE.
    slip_zip = _make_zip_upload({"../etc/passwd": b"root:x:0:0"})
    slip_resp = client.post(url, {"file": slip_zip}, format="multipart")
    assert slip_resp.status_code == 400
    assert slip_resp.json()["error"]["code"] == "INVALID_ZIP_ARCHIVE"

    # Malformed subtask_points JSON rejected with 400 INVALID_PAYLOAD.
    bad_json = client.post(
        url,
        {
            "file": _make_zip_upload({"p_1.in": b"1\n", "p_1.out": b"1\n"}),
            "subtask_points": "not-json",
        },
        format="multipart",
    )
    assert bad_json.status_code == 400
    assert bad_json.json()["error"]["code"] == "INVALID_PAYLOAD"

    # Missing problem returns 404.
    not_found = client.post(
        "/api/reejudge/v1/admin/problems/999999/bundles/",
        {"file": _make_zip_upload({"p_1.in": b"1\n", "p_1.out": b"1\n"})},
        format="multipart",
    )
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
