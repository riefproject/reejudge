from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from reejudge.core.helpers.time_helper import utc_now_ms
from reejudge.core.hmac_auth import sign_worker_request
from reejudge.core.interfaces.access_interface import UserLike
from reejudge.modules.problems.models import BankProblem, ProblemConfig

User = get_user_model()
COURSE_A = "course-v1:Polban+CS101+2026"
COURSE_B = "course-v1:Polban+CS202+2026"


def _make_zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _create_user(username: str, *, is_staff: bool = False) -> AbstractBaseUser:
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="pw",
        is_staff=is_staff,
    )


@pytest.mark.django_db
def test_bank_problem_direct_bundle_files_plan_and_worker_download(tmp_path: Path) -> None:
    staff = _create_user("bank_bundle_staff", is_staff=True)
    client = APIClient()
    client.force_authenticate(user=staff)

    with override_settings(
        MEDIA_ROOT=str(tmp_path),
        REEJUDGE_WORKER_API_KEY="test-worker-key",
        REEJUDGE_WORKER_HMAC_SECRET="test-worker-secret",
    ):
        # 1. Create a standalone canonical BankProblem (0 placements).
        create_resp = client.post(
            "/api/reejudge/v1/admin/bank-problems/",
            {
                "slug": "sum-two-bank",
                "title": "Sum Two Numbers (Bank)",
                "statement_format": "MARKDOWN",
                "statement_source": "Output `a + b`.",
                "visibility": "SHARED_STAFF",
                "scoring_style": "IOI",
            },
            format="json",
        )
        assert create_resp.status_code == 201, create_resp.content
        bank_id = create_resp.data["id"]
        assert create_resp.data["placement_count"] == 0
        assert create_resp.data["active_bundle_id"] is None
        assert create_resp.data["test_data"] == []

        # 2. Upload ZIP directly to BankProblem.
        zip_bytes = _make_zip_bytes(
            {
                "sum_sample_1.in": b"1 2\n",
                "sum_sample_1.out": b"3\n",
                "sum_1_1.in": b"10 20\n",
                "sum_1_1.out": b"30\n",
            }
        )
        upload_resp = client.post(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/",
            {
                "file": SimpleUploadedFile("tc.zip", zip_bytes, content_type="application/zip"),
                "subtask_points": '{"1": 100}',
            },
            format="multipart",
        )
        assert upload_resp.status_code == 201, upload_resp.content
        bundle_id = upload_resp.data["id"]
        bundle_sha = upload_resp.data["sha256"]
        assert upload_resp.data["is_active"] is True
        assert upload_resp.data["verification_status"] == "READY"

        # 3. Detail endpoint exposes active_bundle_id, test_data, subtask_points.
        detail_resp = client.get(f"/api/reejudge/v1/admin/bank-problems/{bank_id}/")
        assert detail_resp.status_code == 200
        assert detail_resp.data["active_bundle_id"] == bundle_id
        assert detail_resp.data["subtask_points"] == [100.0]
        assert len(detail_resp.data["test_data"]) == 2

        # 4. List, preview, and download files directly on BankProblem bundle.
        files_resp = client.get(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id}/files/"
        )
        assert files_resp.status_code == 200
        paths = {f["path"] for f in files_resp.data["files"]}
        assert "sum_1_1.in" in paths
        assert "sum_sample_1.in" in paths

        content_resp = client.get(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id}/files/content/",
            {"path": "sum_1_1.in"},
        )
        assert content_resp.status_code == 200
        assert content_resp.data["content"] == "10 20\n"

        dl_resp = client.get(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id}/files/download/",
            {"path": "sum_1_1.out"},
        )
        assert dl_resp.status_code == 200
        assert b"".join(dl_resp.streaming_content) == b"30\n"

        # 5. Upload one additional file directly via /files/ and auto-populate.
        add_file_resp = client.post(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/files/",
            {
                "file": SimpleUploadedFile("sum_1_2.in", b"5 7\n", content_type="text/plain"),
                "path": "sum_1_2.in",
            },
            format="multipart",
        )
        assert add_file_resp.status_code == 201, add_file_resp.content
        bundle_id_2 = add_file_resp.data["id"]

        add_out_resp = client.post(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id_2}/files/",
            {
                "file": SimpleUploadedFile("sum_1_2.out", b"12\n", content_type="text/plain"),
                "path": "sum_1_2.out",
            },
            format="multipart",
        )
        assert add_out_resp.status_code == 201, add_out_resp.content
        bundle_id_3 = add_out_resp.data["id"]

        auto_resp = client.post(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/auto-populate/",
            {"grading_type": "BATCH", "scoring_style": "IOI"},
            format="json",
        )
        assert auto_resp.status_code == 200, auto_resp.content
        assert auto_resp.data["subtask_points"] == [100.0]
        group_1 = next(g for g in auto_resp.data["test_data"] if g["id"] == 1)
        assert len(group_1["test_cases"]) == 2

        # 6. PATCH BankProblem with explicit grading plan (test_data + subtask_points).
        patch_resp = client.patch(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/",
            {
                "test_data": [
                    {
                        "id": 1,
                        "test_cases": [
                            {"input": "sum_1_1.in", "output": "sum_1_1.out", "subtask_ids": [1]},
                            {"input": "sum_1_2.in", "output": "sum_1_2.out", "subtask_ids": [1]},
                        ],
                    }
                ],
                "subtask_points": [100.0],
            },
            format="json",
        )
        assert patch_resp.status_code == 200, patch_resp.content
        assert len(patch_resp.data["test_data"]) == 1
        assert len(patch_resp.data["test_data"][0]["test_cases"]) == 2
        assert patch_resp.data["subtask_points"] == [100.0]

        # 7. Delete single file from bundle collection.
        del_resp = client.delete(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id_3}/files/?path=sum_1_2.out"
        )
        assert del_resp.status_code == 200, del_resp.content

        # 8. Worker HMAC download works for problem_id=0 (standalone BankProblem verify flow).
        worker_path = f"/api/reejudge/v1/worker/problems/0/bundle/{bundle_sha}/"
        ts = str(utc_now_ms() // 1000)
        sig = sign_worker_request("GET", worker_path, ts, "test-worker-secret")
        worker_client = APIClient()
        worker_resp = worker_client.get(
            worker_path,
            HTTP_AUTHORIZATION="Bearer test-worker-key",
            HTTP_X_REEJUDGE_TIMESTAMP=ts,
            HTTP_X_REEJUDGE_SIGNATURE=sig,
        )
        assert worker_resp.status_code == 200, worker_resp.content
        assert worker_resp["X-Bundle-SHA256"] == bundle_sha


@pytest.mark.django_db
def test_bank_problem_bundle_rbac_shared_readonly_vs_owner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _create_user("bank_owner", is_staff=False)
    other_staff = _create_user("bank_other_staff", is_staff=False)
    learner = _create_user("bank_learner", is_staff=False)

    # Create placements in two courses so course-staff discovery knows COURSE_A & COURSE_B.
    ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@rbac_a",
        course_id=COURSE_A,
        slug="rbac-a",
        title="RBAC A",
    )
    ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS202+2026+type@reejudge+block@rbac_b",
        course_id=COURSE_B,
        slug="rbac-b",
        title="RBAC B",
    )

    from reejudge.core import host_registry

    class _FakeCourseAccessAdapter:
        def is_enrolled(self, user: UserLike, course_id: str) -> bool:
            return self.is_course_staff(user, course_id)

        def is_course_staff(self, user: UserLike, course_id: str) -> bool:
            if user.id == owner.id and course_id == COURSE_A:
                return True
            if user.id == other_staff.id and course_id == COURSE_B:
                return True
            return bool(user.is_staff or user.is_superuser)

    monkeypatch.setattr(host_registry, "_course_access_adapter", _FakeCourseAccessAdapter())

    with override_settings(MEDIA_ROOT=str(tmp_path)):
        owner_client = APIClient()
        owner_client.force_authenticate(user=owner)

        create_resp = owner_client.post(
            "/api/reejudge/v1/admin/bank-problems/",
            {
                "slug": "shared-bank-tc",
                "title": "Shared Bank TC",
                "visibility": "SHARED_STAFF",
            },
            format="json",
        )
        assert create_resp.status_code == 201, create_resp.content
        bank_id = create_resp.data["id"]
        assert BankProblem.objects.get(id=bank_id).owner_user_id == owner.id

        zip_bytes = _make_zip_bytes(
            {
                "p_1.in": b"1\n",
                "p_1.out": b"2\n",
            }
        )
        upload_resp = owner_client.post(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/",
            {"file": SimpleUploadedFile("tc.zip", zip_bytes, content_type="application/zip")},
            format="multipart",
        )
        assert upload_resp.status_code == 201
        bundle_id = upload_resp.data["id"]

        # Another course staff can read/list/preview/auto-populate SHARED_STAFF bundle...
        other_client = APIClient()
        other_client.force_authenticate(user=other_staff)
        assert (
            other_client.get(
                f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id}/files/"
            ).status_code
            == 200
        )
        assert (
            other_client.get(
                f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id}/files/content/",
                {"path": "p_1.in"},
            ).status_code
            == 200
        )
        assert (
            other_client.post(
                f"/api/reejudge/v1/admin/bank-problems/{bank_id}/auto-populate/",
                {},
                format="json",
            ).status_code
            == 200
        )

        # ...but cannot mutate (upload / add file / delete file).
        assert (
            other_client.post(
                f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/",
                {"file": SimpleUploadedFile("tc2.zip", zip_bytes, content_type="application/zip")},
                format="multipart",
            ).status_code
            == 403
        )
        assert (
            other_client.post(
                f"/api/reejudge/v1/admin/bank-problems/{bank_id}/files/",
                {
                    "file": SimpleUploadedFile("p_2.in", b"3\n", content_type="text/plain"),
                    "path": "p_2.in",
                },
                format="multipart",
            ).status_code
            == 403
        )
        assert (
            other_client.delete(
                f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id}/files/?path=p_1.in"
            ).status_code
            == 403
        )

        # Plain learner is forbidden from reading or writing.
        learner_client = APIClient()
        learner_client.force_authenticate(user=learner)
        assert (
            learner_client.get(
                f"/api/reejudge/v1/admin/bank-problems/{bank_id}/bundles/{bundle_id}/files/"
            ).status_code
            == 403
        )
