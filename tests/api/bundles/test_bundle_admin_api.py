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

    client.force_authenticate(user=learner)
    forbidden = client.post(
        url,
        {"file": _make_zip_upload({"p_1.in": b"1\n", "p_1.out": b"1\n"})},
        format="multipart",
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "PERMISSION_DENIED"
    assert "manifest_json" not in forbidden.json()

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

    slip_zip = _make_zip_upload({"../etc/passwd": b"root:x:0:0"})
    slip_resp = client.post(url, {"file": slip_zip}, format="multipart")
    assert slip_resp.status_code == 400
    assert slip_resp.json()["error"]["code"] == "INVALID_ZIP_ARCHIVE"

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

    not_found = client.post(
        "/api/reejudge/v1/admin/problems/999999/bundles/",
        {"file": _make_zip_upload({"p_1.in": b"1\n", "p_1.out": b"1\n"})},
        format="multipart",
    )
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


@pytest.mark.django_db
def test_admin_bundle_file_reveal_api(tmp_path: Path, settings: object) -> None:
    settings.STORAGES = {  # type: ignore[attr-defined]
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(tmp_path)},
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
    problem = _create_problem("reveal")
    learner = User.objects.create_user(username="reveal_learner", password="secret")
    staff = User.objects.create_user(username="reveal_staff", password="secret", is_staff=True)
    url = f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/"

    client = APIClient()
    client.force_authenticate(user=staff)
    uploaded = client.post(
        url,
        {
            "file": _make_zip_upload(
                {"p_1.in": b"1 2\n", "p_1.out": b"3\n", "blob.bin": b"\x00\xff"}
            )
        },
        format="multipart",
    )
    assert uploaded.status_code == 201
    bundle_id = uploaded.json()["id"]
    files_url = f"{url}{bundle_id}/files/"
    content_url = f"{files_url}content/?path=p_1.in"
    binary_url = f"{files_url}content/?path=blob.bin"
    download_url = f"{files_url}download/?path=p_1.out"

    listed = client.get(files_url)
    assert listed.status_code == 200
    listing = listed.json()
    assert listing["bundle_id"] == bundle_id
    categories = {item["path"]: item["category"] for item in listing["files"]}
    assert categories["p_1.in"] == "test_case_input"
    assert any(item["path"] == "manifest.json" for item in listing["files"])

    preview = client.get(content_url)
    assert preview.status_code == 200
    assert preview.json()["content"] == "1 2\n"
    assert preview.json()["encoding"] == "utf-8"

    binary = client.get(binary_url)
    assert binary.status_code == 200
    assert binary.json()["encoding"] == "base64"

    download = client.get(download_url)
    assert download.status_code == 200
    assert b"".join(download.streaming_content) == b"3\n"

    missing_path = client.get(files_url + "content/")
    assert missing_path.status_code == 400
    assert missing_path.json()["error"]["code"] == "INVALID_PAYLOAD"

    unknown_file = client.get(files_url + "content/?path=missing.in")
    assert unknown_file.status_code == 404
    assert unknown_file.json()["error"]["code"] == "RESOURCE_NOT_FOUND"

    unknown_bundle = client.get(
        f"/api/reejudge/v1/admin/problems/{problem.id}/bundles/999999/files/"
    )
    assert unknown_bundle.status_code == 404

    client.force_authenticate(user=learner)
    forbidden = client.get(files_url)
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "PERMISSION_DENIED"

    client.force_authenticate(user=staff)
    single_upload = client.post(
        files_url,
        {
            "file": SimpleUploadedFile("notes.txt", b"helper notes\n", content_type="text/plain"),
            "path": "helpers/notes.txt",
        },
        format="multipart",
    )
    assert single_upload.status_code == 201
    updated_bundle = single_upload.json()
    assert updated_bundle["id"] != bundle_id
    assert updated_bundle["is_active"] is True
    assert "helpers/notes.txt" in {
        item["path"] for item in client.get(f"{url}{updated_bundle['id']}/files/").json()["files"]
    }

    deleted = client.delete(f"{url}{updated_bundle['id']}/files/?path=helpers%2Fnotes.txt")
    assert deleted.status_code == 200
    assert deleted.json()["id"] != updated_bundle["id"]
    assert "helpers/notes.txt" not in {
        item["path"] for item in client.get(f"{url}{deleted.json()['id']}/files/").json()["files"]
    }

    draft = client.delete(f"{url}{deleted.json()['id']}/files/?path=p_1.out")
    assert draft.status_code == 202
    assert draft.json()["verification_status"] == "FAILED"
    assert draft.json()["is_active"] is False
    assert draft.json()["verification_log"]
    restored = client.post(
        f"{url}{draft.json()['id']}/files/",
        {
            "file": SimpleUploadedFile("p_1.out", b"3\n", content_type="text/plain"),
            "path": "p_1.out",
        },
        format="multipart",
    )
    assert restored.status_code == 201
    assert restored.json()["verification_status"] == "READY"
    assert restored.json()["is_active"] is True


@pytest.mark.django_db
def test_admin_can_upload_single_files_before_any_zip_bundle_exists(
    tmp_path: Path,
    settings: object,
) -> None:
    settings.MEDIA_ROOT = str(tmp_path)  # type: ignore[attr-defined]
    problem = ProblemConfig.objects.create(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@direct_files_1",
        course_id="course-v1:Org+CS101+2026",
        slug="direct-files",
    )
    User = get_user_model()
    staff = User.objects.create_user(username="direct_staff", password="secret", is_staff=True)
    client = APIClient()
    client.force_authenticate(user=staff)

    direct_url = f"/api/reejudge/v1/admin/problems/{problem.id}/files/"
    first = client.post(
        direct_url,
        {"file": SimpleUploadedFile("p_1.in", b"2 3\n", content_type="text/plain")},
        format="multipart",
    )
    assert first.status_code == 202
    assert first.json()["verification_status"] == "FAILED"
    assert first.json()["is_active"] is False

    second = client.post(
        direct_url,
        {"file": SimpleUploadedFile("p_1.out", b"5\n", content_type="text/plain")},
        format="multipart",
    )
    assert second.status_code == 201
    assert second.json()["verification_status"] == "READY"
    assert second.json()["is_active"] is True
