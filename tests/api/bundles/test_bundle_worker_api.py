from __future__ import annotations

import hashlib
import io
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

_WORKER_KEY = "test-worker-api-key"
_WORKER_SECRET = "test-worker-hmac-secret"


def _make_zip_upload(entries: dict[str, bytes]) -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return SimpleUploadedFile("tc.zip", buf.getvalue(), content_type="application/zip")


def _worker_headers(
    path: str,
    *,
    timestamp: int | None = None,
    api_key: str = _WORKER_KEY,
    hmac_secret: str = _WORKER_SECRET,
    signature_override: str | None = None,
) -> dict[str, str]:
    ts = int(utc_now().timestamp()) if timestamp is None else timestamp
    sig = (
        signature_override
        if signature_override is not None
        else sign_worker_request("GET", path, ts, hmac_secret)
    )
    return {
        "HTTP_AUTHORIZATION": f"Bearer {api_key}",
        "HTTP_X_REEJUDGE_TIMESTAMP": str(ts),
        "HTTP_X_REEJUDGE_SIGNATURE": sig,
    }


@pytest.mark.django_db
def test_worker_bundle_download_hmac_auth_and_streaming(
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
    settings.REEJUDGE_WORKER_API_KEY = _WORKER_KEY  # type: ignore[attr-defined]
    settings.REEJUDGE_WORKER_HMAC_SECRET = _WORKER_SECRET  # type: ignore[attr-defined]
    settings.REEJUDGE_HMAC_MAX_SKEW_SECONDS = 60  # type: ignore[attr-defined]

    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@worker_dl",
        course_id="course-v1:Polban+CS101+2026",
        slug="worker-dl",
    )
    staff = User.objects.create_user(username="worker_dl_staff", password="secret", is_staff=True)

    admin_client = APIClient()
    admin_client.force_authenticate(user=staff)
    upload = admin_client.post(
        f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/",
        {"file": _make_zip_upload({"prob_1.in": b"42\n", "prob_1.out": b"84\n"})},
        format="multipart",
    )
    assert upload.status_code == 201
    sha256 = upload.json()["sha256"]

    worker_client = APIClient()
    download_path = f"/api/reejudge/v1/worker/problems/{problem.id}/bundle/{sha256}/"

    # Valid HMAC -> 200 streaming ZIP with matching SHA-256 & manifest.json.
    ok = worker_client.get(download_path, **_worker_headers(download_path))
    assert ok.status_code == 200
    assert ok["Content-Type"] == "application/zip"
    assert ok["X-Bundle-SHA256"] == sha256
    body = b"".join(ok.streaming_content)
    assert hashlib.sha256(body).hexdigest() == sha256
    with zipfile.ZipFile(io.BytesIO(body), "r") as zf:
        assert "manifest.json" in zf.namelist()
        assert zf.read("prob_1.in") == b"42\n"

    # Expired timestamp -> 401.
    expired_ts = int(utc_now().timestamp()) - 61
    expired = worker_client.get(
        download_path, **_worker_headers(download_path, timestamp=expired_ts)
    )
    assert expired.status_code == 401
    assert expired.json()["error"]["code"] == "INVALID_HMAC_SIGNATURE"

    # Wrong Bearer key -> 401.
    wrong_key = worker_client.get(
        download_path,
        **_worker_headers(download_path, api_key="wrong-key"),
    )
    assert wrong_key.status_code == 401
    assert wrong_key.json()["error"]["code"] == "INVALID_HMAC_SIGNATURE"

    # Tampered signature -> 401.
    tampered = worker_client.get(
        download_path,
        **_worker_headers(download_path, signature_override="0" * 64),
    )
    assert tampered.status_code == 401
    assert tampered.json()["error"]["code"] == "INVALID_HMAC_SIGNATURE"

    # Missing bundle -> 404.
    missing_path = f"/api/reejudge/v1/worker/problems/{problem.id}/bundle/{'f' * 64}/"
    not_found = worker_client.get(missing_path, **_worker_headers(missing_path))
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


@pytest.mark.django_db
def test_swagger_schema_includes_bundle_endpoints() -> None:
    client = APIClient()
    resp = client.get("/api/reejudge/v1/schema/")
    assert resp.status_code == 200
    schema = resp.content.decode("utf-8")
    assert "/api/reejudge/v1/admin/problems/{problem_id}/bundles/" in schema
    assert "/api/reejudge/v1/worker/problems/{problem_id}/bundle/{sha256}/" in schema
