from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.hmac_auth import sign_worker_request
from reejudge.modules.problems.models import ProblemConfig

COURSE_A = "course-v1:Polban+SQRT+2027"
COURSE_B = "course-v1:Polban+SEGTREE+2027"


def _make_tc_zip(slug: str, inp: str, out: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{slug}_sample_1.in", "1 2\n")
        zf.writestr(f"{slug}_sample_1.out", "3\n")
        zf.writestr(f"{slug}_1.in", inp)
        zf.writestr(f"{slug}_1.out", out)
    return buf.getvalue()


@pytest.mark.django_db
def test_bundle_upload_blocked_when_shared_and_isolated_after_fork(
    tmp_path: Path,
) -> None:
    api_key = "test-worker-key"
    hmac_secret = "test-hmac-secret"
    with override_settings(
        MEDIA_ROOT=str(tmp_path),
        REEJUDGE_WORKER_API_KEY=api_key,
        REEJUDGE_WORKER_HMAC_SECRET=hmac_secret,
    ):
        user_model = get_user_model()
        staff = user_model.objects.create_user(
            username="bundle_fork_staff", password="pw", is_staff=True
        )
        client = APIClient()
        client.force_authenticate(user=staff)

        unit_a = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+SQRT+2027+type@reejudge+block@bfk1",
            course_id=COURSE_A,
            slug="rmq",
            title="RMQ A",
        )
        unit_b = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+SEGTREE+2027+type@reejudge+block@bfk2",
            course_id=COURSE_B,
            slug="rmq",
            title="RMQ B",
        )

        # Upload v1 bundle on Unit A while solo
        v1_zip = _make_tc_zip("rmq", "10 20\n", "30\n")
        up_v1 = client.post(
            f"/api/reejudge/v1/admin/problems/{unit_a.id}/bundles/",
            {"file": SimpleUploadedFile("v1.zip", v1_zip, content_type="application/zip")},
            format="multipart",
        )
        assert up_v1.status_code == 201
        v1_sha = up_v1.data["sha256"]
        v1_id = up_v1.data["id"]

        # Link Unit B to Unit A's canonical bank problem -> now shared by 2 units!
        attach_b = client.post(
            f"/api/reejudge/v1/admin/problems/{unit_b.id}/attach-bank-problem/",
            {"source_placement_id": unit_a.id, "mode": "LINK"},
            format="json",
        )
        assert attach_b.status_code == 200
        assert attach_b.data["active_bundle_id"] == v1_id

        # Uploading bundle to Unit B while linked/shared -> 409 SHARED_PROBLEM_FORK_REQUIRED!
        v2_zip = _make_tc_zip("rmq", "100 200\n", "300\n")
        blocked_up = client.post(
            f"/api/reejudge/v1/admin/problems/{unit_b.id}/bundles/",
            {"file": SimpleUploadedFile("v2.zip", v2_zip, content_type="application/zip")},
            format="multipart",
        )
        assert blocked_up.status_code == 409
        assert blocked_up.data["error"]["code"] == "SHARED_PROBLEM_FORK_REQUIRED"

        # Fork Unit B -> independent copy starts with cloned v1 bundle, then v2 isolates Unit A!
        fork_resp = client.post(
            f"/api/reejudge/v1/admin/problems/{unit_b.id}/fork-bank-problem/",
            {"title": "RMQ B Hard"},
            format="json",
        )
        assert fork_resp.status_code == 200
        assert fork_resp.data["bank_problem_id"] != unit_a.bank_problem_id
        assert fork_resp.data["active_bundle_id"] is not None

        up_v2 = client.post(
            f"/api/reejudge/v1/admin/problems/{unit_b.id}/bundles/",
            {"file": SimpleUploadedFile("v2.zip", v2_zip, content_type="application/zip")},
            format="multipart",
        )
        assert up_v2.status_code == 201
        v2_sha = up_v2.data["sha256"]
        v2_id = up_v2.data["id"]
        assert v2_sha != v1_sha

        cfg_a = client.get(f"/api/reejudge/v1/admin/problems/{unit_a.id}/config/")
        cfg_b = client.get(f"/api/reejudge/v1/admin/problems/{unit_b.id}/config/")
        assert cfg_a.data["active_bundle_id"] == v1_id
        assert cfg_b.data["active_bundle_id"] == v2_id

        # Worker HMAC downloads work for Unit A (v1) and Unit B (v2 & cloned v1).
        worker_client = APIClient()
        ts = int(utc_now().timestamp())
        for pid, sha in ((unit_a.id, v1_sha), (unit_b.id, v2_sha), (unit_b.id, v1_sha)):
            path = f"/api/reejudge/v1/worker/problems/{pid}/bundle/{sha}/"
            sig = sign_worker_request("GET", path, ts, hmac_secret)
            resp = worker_client.get(
                path,
                HTTP_AUTHORIZATION=f"Bearer {api_key}",
                HTTP_X_REEJUDGE_TIMESTAMP=str(ts),
                HTTP_X_REEJUDGE_SIGNATURE=sig,
            )
            assert resp.status_code == 200
            assert resp["X-Bundle-SHA256"] == sha
