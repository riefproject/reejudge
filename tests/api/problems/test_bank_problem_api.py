from __future__ import annotations

from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from reejudge.modules.problems.models import ProblemConfig

COURSE_SQRT = "course-v1:Polban+SQRT+2027"
COURSE_SEGTREE = "course-v1:Polban+SEGTREE+2027"
_MINIMAL_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.mark.django_db
def test_problem_bank_lifecycle_shared_override_fork_and_assets(tmp_path: Path) -> None:
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        user_model = get_user_model()
        owner_staff = user_model.objects.create_user(
            username="bank_owner", password="pw", is_staff=False
        )
        other_staff = user_model.objects.create_user(
            username="bank_other_staff", password="pw", is_staff=False
        )
        global_staff = user_model.objects.create_user(
            username="bank_global", password="pw", is_staff=True
        )
        learner_sqrt = user_model.objects.create_user(
            username="learner_sqrt", password="pw", is_staff=False
        )
        outsider = user_model.objects.create_user(
            username="outsider", password="pw", is_staff=False
        )

        owner_staff.staff_course_ids = {COURSE_SQRT}
        other_staff.staff_course_ids = {COURSE_SEGTREE}
        learner_sqrt.enrolled_course_ids = {COURSE_SQRT}
        outsider.enrolled_course_ids = set()

        unit_sqrt = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+SQRT+2027+type@reejudge+block@rmq",
            course_id=COURSE_SQRT,
            slug="rmq-sqrt",
            title="RMQ (Sqrt)",
        )
        unit_segtree = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+SEGTREE+2027+type@reejudge+block@rmq",
            course_id=COURSE_SEGTREE,
            slug="rmq-segtree",
            title="RMQ (Segtree)",
        )
        unit_segtree_2 = ProblemConfig.objects.create(
            usage_key="block-v1:Polban+SEGTREE+2027+type@reejudge+block@rmq2",
            course_id=COURSE_SEGTREE,
            slug="rmq-segtree-2",
            title="RMQ (Segtree 2)",
        )

        owner_client = APIClient()
        owner_client.force_authenticate(user=owner_staff)
        other_client = APIClient()
        other_client.force_authenticate(user=other_staff)
        global_client = APIClient()
        global_client.force_authenticate(user=global_staff)
        learner_client = APIClient()
        learner_client.force_authenticate(user=learner_sqrt)
        outsider_client = APIClient()
        outsider_client.force_authenticate(user=outsider)

        # Learner cannot access bank problems
        assert learner_client.get("/api/reejudge/v1/admin/bank-problems/").status_code == 403

        # 1) Create canonical BankProblem with Markdown + inline HTML
        create_resp = owner_client.post(
            "/api/reejudge/v1/admin/bank-problems/",
            {
                "slug": "range-min-query",
                "title": "Range Minimum Query",
                "statement_format": "MARKDOWN",
                "statement_source": "## Problem\nFind **minimum** in range. <script>bad()</script>",
                "time_limit_ms": 2000,
                "memory_limit_kb": 262144,
                "visibility": "SHARED_STAFF",
            },
            format="json",
        )
        assert create_resp.status_code == 201
        bank_id = create_resp.data["id"]
        assert create_resp.data["can_edit"] is True
        assert "<h2>Problem</h2>" in create_resp.data["statement_html"]
        assert "<script>" not in create_resp.data["statement_html"]

        # Preview endpoint renders dual Markdown+HTML cleanly
        preview_resp = owner_client.post(
            "/api/reejudge/v1/admin/bank-problems/preview-statement/",
            {"statement_format": "MARKDOWN", "statement_source": "**Hi** <em>there</em>"},
            format="json",
        )
        assert preview_resp.status_code == 200
        assert "<strong>Hi</strong>" in preview_resp.data["statement_html"]
        assert "<em>there</em>" in preview_resp.data["statement_html"]

        # 2) Upload statement image asset to canonical BankProblem
        upload_resp = owner_client.post(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/assets/",
            {"file": SimpleUploadedFile("diagram.png", _MINIMAL_PNG, content_type="image/png")},
            format="multipart",
        )
        assert upload_resp.status_code == 201
        asset_url = upload_resp.data["url"]
        assert asset_url == f"/api/reejudge/v1/bank-problems/{bank_id}/assets/diagram.png/"

        # Non-owner course staff can view SHARED_STAFF bank problem, cannot edit root
        view_other = other_client.get(f"/api/reejudge/v1/admin/bank-problems/{bank_id}/")
        assert view_other.status_code == 200
        assert view_other.data["can_edit"] is False
        edit_other = other_client.patch(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/",
            {"title": "Hijacked"},
            format="json",
        )
        assert edit_other.status_code == 403

        # 3) Attach Unit A (Sqrt) directly to root & Unit B (Segtree) directly to root
        attach_a = owner_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_sqrt.id}/attach-bank-problem/",
            {"bank_problem_id": bank_id},
            format="json",
        )
        assert attach_a.status_code == 200
        assert attach_a.data["bank_problem_id"] == bank_id

        attach_b = other_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/attach-bank-problem/",
            {"bank_problem_id": bank_id},
            format="json",
        )
        assert attach_b.status_code == 200
        assert attach_b.data["bank_problem_id"] == bank_id
        assert attach_b.data["shared_placement_count"] == 2

        # Flat 1-level indirection: Unit C attaches via source_placement_id=Unit B -> root!
        attach_c = other_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_segtree_2.id}/attach-bank-problem/",
            {"source_placement_id": unit_segtree.id},
            format="json",
        )
        assert attach_c.status_code == 200
        assert attach_c.data["bank_problem_id"] == bank_id
        assert attach_c.data["shared_placement_count"] == 3

        # Cannot delete referenced bank problem -> 409 PROBLEM_IN_USE
        del_in_use = owner_client.delete(f"/api/reejudge/v1/admin/bank-problems/{bank_id}/")
        assert del_in_use.status_code == 409
        assert del_in_use.data["error"]["code"] == "PROBLEM_IN_USE"

        # 4) Owner fixes typo & embeds uploaded image -> reflected in Unit A & Unit B immediately!
        patch_root = owner_client.patch(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/",
            {"statement_source": f"Updated statement ![diag]({asset_url})"},
            format="json",
        )
        assert patch_root.status_code == 200

        learner_editor = learner_client.get(
            f"/api/reejudge/v1/problems/{unit_sqrt.id}/editor-state/"
        )
        assert learner_editor.status_code == 200
        assert "Updated statement" in learner_editor.data["statement_html"]
        assert learner_editor.data["time_limit_ms"] == 2000

        # Enrolled learner can fetch statement image asset; outsider gets 403
        asset_ok = learner_client.get(asset_url)
        assert asset_ok.status_code == 200
        assert asset_ok["X-Content-Type-Options"] == "nosniff"
        assert outsider_client.get(asset_url).status_code == 403

        # 5) Shared Problem Guard: implicit grading edit on shared Unit B rejected with 409!
        blocked = other_client.patch(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/config/",
            {"time_limit_ms": 500},
            format="json",
        )
        assert blocked.status_code == 409
        assert blocked.data["error"]["code"] == "SHARED_PROBLEM_OVERRIDE_REQUIRED"

        # Activate Grading Override on Unit B (Segtree) -> set 500ms, Unit A (Sqrt) stays 2000ms!
        override_resp = other_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/grading-override/",
            {"label": "Segtree 0.5s"},
            format="json",
        )
        assert override_resp.status_code == 200
        assert override_resp.data["is_grading_overridden"] is True

        update_b = other_client.patch(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/config/",
            {"time_limit_ms": 500},
            format="json",
        )
        assert update_b.status_code == 200
        assert update_b.data["time_limit_ms"] == 500

        cfg_a = owner_client.get(f"/api/reejudge/v1/admin/problems/{unit_sqrt.id}/config/")
        assert cfg_a.status_code == 200
        assert cfg_a.data["time_limit_ms"] == 2000
        assert cfg_a.data["is_grading_overridden"] is False

        # Reset override on Unit B -> returns to 2000ms root default
        reset_b = other_client.delete(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/grading-override/"
        )
        assert reset_b.status_code == 200
        assert reset_b.data["is_grading_overridden"] is False
        assert reset_b.data["time_limit_ms"] == 2000

        # 6) Fork Unit B -> creates new independent root BankProblem + clones assets + rewrites URL!
        fork_resp = other_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/fork-bank-problem/",
            {"title": "RMQ Segtree Hard", "slug": "rmq-segtree-hard"},
            format="json",
        )
        assert fork_resp.status_code == 200
        forked_bank_id = fork_resp.data["bank_problem_id"]
        assert forked_bank_id != bank_id
        assert (
            f"/bank-problems/{forked_bank_id}/assets/diagram.png/"
            in fork_resp.data["statement_html"]
        )

        # New owner (other_staff) CAN edit the forked bank problem
        fork_detail = other_client.get(f"/api/reejudge/v1/admin/bank-problems/{forked_bank_id}/")
        assert fork_detail.status_code == 200
        assert fork_detail.data["forked_from_id"] == bank_id
        assert fork_detail.data["can_edit"] is True
        assert len(fork_detail.data["assets"]) == 1

        # 7) Delete an unreferenced BankProblem succeeds with 204
        orphan = global_client.post(
            "/api/reejudge/v1/admin/bank-problems/",
            {"slug": "temp-orphan", "title": "Temp Orphan"},
            format="json",
        )
        assert orphan.status_code == 201
        del_ok = global_client.delete(f"/api/reejudge/v1/admin/bank-problems/{orphan.data['id']}/")
        assert del_ok.status_code == 204
