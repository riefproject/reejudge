from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.hmac_auth import sign_worker_request
from reejudge.modules.problems.models import ProblemConfig

User = get_user_model()

_API_KEY = "e2e-worker-api-key"
_HMAC_SECRET = "e2e-worker-hmac-secret"


def _zip_upload(entries: dict[str, bytes], name: str = "judgels.zip") -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, payload in entries.items():
            zf.writestr(path, payload)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="application/zip")


def _signed_headers(path: str) -> dict[str, str]:
    ts = int(utc_now().timestamp())
    sig = sign_worker_request("GET", path, ts, _HMAC_SECRET)
    return {
        "HTTP_AUTHORIZATION": f"Bearer {_API_KEY}",
        "HTTP_X_REEJUDGE_TIMESTAMP": str(ts),
        "HTTP_X_REEJUDGE_SIGNATURE": sig,
    }


@pytest.mark.django_db
def test_end_to_end_bundle_upload_manifest_hmac_download_and_versioning(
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
    settings.REEJUDGE_WORKER_API_KEY = _API_KEY  # type: ignore[attr-defined]
    settings.REEJUDGE_WORKER_HMAC_SECRET = _HMAC_SECRET  # type: ignore[attr-defined]
    settings.REEJUDGE_HMAC_MAX_SKEW_SECONDS = 60  # type: ignore[attr-defined]

    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@e2e_bundle",
        course_id="course-v1:Polban+CS101+2026",
        slug="e2e-subtasks",
    )
    staff = User.objects.create_user(username="e2e_staff", password="secret", is_staff=True)
    staff_client = APIClient()
    staff_client.force_authenticate(user=staff)

    upload_url = f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/"
    v1_resp = staff_client.post(
        upload_url,
        {
            "file": _zip_upload(
                {
                    "testdata/sum_sample_1.in": b"1 2\n",
                    "testdata/sum_sample_1.out": b"3\n",
                    "testdata/sum_1_1.in": b"10 20\n",
                    "testdata/sum_1_1.out": b"30\n",
                    "testdata/sum_2_1.in": b"1000 2000\n",
                    "testdata/sum_2_1.out": b"3000\n",
                }
            ),
            "subtask_points": '{"1": 40, "2": 60}',
        },
        format="multipart",
    )
    assert v1_resp.status_code == 201
    v1_body = v1_resp.json()
    v1_id = v1_body["id"]
    v1_sha = v1_body["sha256"]

    cfg_resp = staff_client.get(f"/api/reejudge/v1/admin/problems/{problem.id}/config/")
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["active_bundle_id"] == v1_id

    worker_client = APIClient()
    v1_dl_path = f"/api/reejudge/v1/worker/problems/{problem.id}/bundle/{v1_sha}/"
    v1_dl = worker_client.get(v1_dl_path, **_signed_headers(v1_dl_path))
    assert v1_dl.status_code == 200
    assert v1_dl["X-Bundle-SHA256"] == v1_sha

    v1_bytes = b"".join(v1_dl.streaming_content)
    assert hashlib.sha256(v1_bytes).hexdigest() == v1_sha
    with zipfile.ZipFile(io.BytesIO(v1_bytes), "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["schema_version"] == 1
        assert manifest["mode"] == "BATCH_WITH_SUBTASKS"
        assert [g["id"] for g in manifest["test_groups"]] == [0, 1, 2]
        assert manifest["subtasks"] == [{"id": 1, "points": 40.0}, {"id": 2, "points": 60.0}]
        assert zf.read("testdata/sum_2_1.out") == b"3000\n"

    v2_resp = staff_client.post(
        upload_url,
        {
            "file": _zip_upload(
                {
                    "testdata/sum_1.in": b"7 8\n",
                    "testdata/sum_1.out": b"15\n",
                }
            )
        },
        format="multipart",
    )
    assert v2_resp.status_code == 201
    v2_body = v2_resp.json()
    assert v2_body["id"] != v1_id
    assert v2_body["sha256"] != v1_sha

    cfg_after = staff_client.get(f"/api/reejudge/v1/admin/problems/{problem.id}/config/")
    assert cfg_after.json()["active_bundle_id"] == v2_body["id"]

    v1_again = worker_client.get(v1_dl_path, **_signed_headers(v1_dl_path))
    assert v1_again.status_code == 200
    assert hashlib.sha256(b"".join(v1_again.streaming_content)).hexdigest() == v1_sha
