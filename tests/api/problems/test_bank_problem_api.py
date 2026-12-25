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
def test_problem_bank_lifecycle_link_direct_fork_and_assets(tmp_path: Path) -> None:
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

        # 1) Create canonical BankProblem with Markdown + inline HTML (flat grading fields)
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
        assert create_resp.data["time_limit_ms"] == 2000
        assert create_resp.data["forked_from_id"] is None
        assert create_resp.data["forked_from_title"] is None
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

        # 3) Attach Unit A (Sqrt) & Unit B (Segtree) with mode=LINK
        attach_a = owner_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_sqrt.id}/attach-bank-problem/",
            {"bank_problem_id": bank_id, "mode": "LINK"},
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

        # Flat 1-level indirection: Unit C links via source_placement_id=Unit B -> root!
        attach_c = other_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_segtree_2.id}/attach-bank-problem/",
            {"source_placement_id": unit_segtree.id, "mode": "LINK"},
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

        # 5) Shared Problem Guard: implicit edit on shared Unit B rejected with 409 FORK REQUIRED!
        blocked = other_client.patch(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/config/",
            {"time_limit_ms": 500},
            format="json",
        )
        assert blocked.status_code == 409
        assert blocked.data["error"]["code"] == "SHARED_PROBLEM_FORK_REQUIRED"

        # Owner can explicitly update canonical shared bank problem via UPDATE_BANK
        update_shared = owner_client.patch(
            f"/api/reejudge/v1/admin/problems/{unit_sqrt.id}/config/",
            {"time_limit_ms": 1500, "grading_edit_scope": "UPDATE_BANK"},
            format="json",
        )
        assert update_shared.status_code == 200
        assert update_shared.data["time_limit_ms"] == 1500

        # Non-owner cannot use UPDATE_BANK on someone else's bank problem
        denied_update_shared = other_client.patch(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/config/",
            {"time_limit_ms": 500, "grading_edit_scope": "UPDATE_BANK"},
            format="json",
        )
        assert denied_update_shared.status_code == 403

        # 6) Fork Unit B -> creates independent BankProblem + clones assets + rewrites URL!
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

        # New owner (other_staff) edits forked problem freely without affecting parent!
        update_fork = other_client.patch(
            f"/api/reejudge/v1/admin/problems/{unit_segtree.id}/config/",
            {"time_limit_ms": 500, "statement_source": "Harder constraints: N <= 10^6"},
            format="json",
        )
        assert update_fork.status_code == 200
        assert update_fork.data["time_limit_ms"] == 500

        cfg_a = owner_client.get(f"/api/reejudge/v1/admin/problems/{unit_sqrt.id}/config/")
        assert cfg_a.status_code == 200
        assert cfg_a.data["time_limit_ms"] == 1500
        assert "Updated statement" in cfg_a.data["statement_html"]

        fork_detail = other_client.get(f"/api/reejudge/v1/admin/bank-problems/{forked_bank_id}/")
        assert fork_detail.status_code == 200
        assert fork_detail.data["forked_from_id"] == bank_id
        assert fork_detail.data["forked_from_title"] == "Range Minimum Query"
        assert fork_detail.data["can_edit"] is True
        assert len(fork_detail.data["assets"]) == 1

        # 7) Direct Fork directly inside Problem Bank (POST /admin/bank-problems/{id}/fork/)
        direct_fork = other_client.post(
            f"/api/reejudge/v1/admin/bank-problems/{bank_id}/fork/",
            {"title": "RMQ B2 Variant", "slug": "rmq-b2", "visibility": "PRIVATE"},
            format="json",
        )
        assert direct_fork.status_code == 201
        assert direct_fork.data["forked_from_id"] == bank_id
        assert direct_fork.data["forked_from_title"] == "Range Minimum Query"
        assert direct_fork.data["visibility"] == "PRIVATE"
        assert direct_fork.data["placement_count"] == 0
        assert direct_fork.data["can_edit"] is True
        assert len(direct_fork.data["assets"]) == 1

        # 8) Attach with mode=FORK creates independent copy directly in 1 call!
        attach_fork = other_client.post(
            f"/api/reejudge/v1/admin/problems/{unit_segtree_2.id}/attach-bank-problem/",
            {"bank_problem_id": bank_id, "mode": "FORK", "title": "RMQ Segtree Copy"},
            format="json",
        )
        assert attach_fork.status_code == 200
        assert attach_fork.data["bank_problem_id"] != bank_id
        assert attach_fork.data["shared_placement_count"] == 1

        # 9) Delete an unreferenced BankProblem succeeds with 204
        orphan = global_client.post(
            "/api/reejudge/v1/admin/bank-problems/",
            {"slug": "temp-orphan", "title": "Temp Orphan"},
            format="json",
        )
        assert orphan.status_code == 201
        del_ok = global_client.delete(f"/api/reejudge/v1/admin/bank-problems/{orphan.data['id']}/")
        assert del_ok.status_code == 204


@pytest.mark.django_db
def test_bank_problem_slug_uniqueness_conflict_and_auto_dedup() -> None:
    from reejudge.modules.problems.services.problem_config_service import ProblemConfigService

    user_model = get_user_model()
    staff = user_model.objects.create_user(username="slug_staff", password="pw", is_staff=True)
    client = APIClient()
    client.force_authenticate(user=staff)

    # 1) Create first bank problem
    r1 = client.post(
        "/api/reejudge/v1/admin/bank-problems/",
        {"slug": "Durasi-Video", "title": "Durasi Video"},
        format="json",
    )
    assert r1.status_code == 201
    assert r1.data["slug"] == "durasi-video"
    b1_id = r1.data["id"]

    # 2) Duplicate slug (exact & case-insensitive) rejected with 409 SLUG_ALREADY_EXISTS
    dup = client.post(
        "/api/reejudge/v1/admin/bank-problems/",
        {"slug": "DURASI-VIDEO", "title": "Duplicate"},
        format="json",
    )
    assert dup.status_code == 409
    assert dup.data["error"]["code"] == "SLUG_ALREADY_EXISTS"

    # 3) Second bank problem cannot PATCH its slug onto b1's slug
    r2 = client.post(
        "/api/reejudge/v1/admin/bank-problems/",
        {"slug": "konversi-detik", "title": "Konversi Detik"},
        format="json",
    )
    assert r2.status_code == 201
    b2_id = r2.data["id"]

    patch_dup = client.patch(
        f"/api/reejudge/v1/admin/bank-problems/{b2_id}/",
        {"slug": "durasi-video"},
        format="json",
    )
    assert patch_dup.status_code == 409
    assert patch_dup.data["error"]["code"] == "SLUG_ALREADY_EXISTS"

    # Patching own slug (same value) succeeds
    patch_self = client.patch(
        f"/api/reejudge/v1/admin/bank-problems/{b2_id}/",
        {"slug": "konversi-detik", "title": "Konversi Detik v2"},
        format="json",
    )
    assert patch_self.status_code == 200

    # 4) Fork without explicit slug auto-uniquifies (-fork, -fork-1); explicit collision -> 409
    f1 = client.post(f"/api/reejudge/v1/admin/bank-problems/{b1_id}/fork/", {}, format="json")
    assert f1.status_code == 201
    assert f1.data["slug"] == "durasi-video-fork"

    f2 = client.post(f"/api/reejudge/v1/admin/bank-problems/{b1_id}/fork/", {}, format="json")
    assert f2.status_code == 201
    assert f2.data["slug"] == "durasi-video-fork-1"

    f_dup = client.post(
        f"/api/reejudge/v1/admin/bank-problems/{b1_id}/fork/",
        {"slug": "konversi-detik"},
        format="json",
    )
    assert f_dup.status_code == 409
    assert f_dup.data["error"]["code"] == "SLUG_ALREADY_EXISTS"

    # 5) Auto-provisioning multiple fresh Studio XBlocks with default "problem" auto-uniquifies
    svc = ProblemConfigService()
    p1 = svc.ensure_problem_for_usage_key(
        usage_key="block-v1:Polban+CS+2027+type@reejudge+block@s1",
        course_id=COURSE_SQRT,
        slug="problem",
    )
    p2 = svc.ensure_problem_for_usage_key(
        usage_key="block-v1:Polban+CS+2027+type@reejudge+block@s2",
        course_id=COURSE_SQRT,
        slug="problem",
    )
    assert p1.slug == "problem"
    assert p2.slug == "problem-1"

    # 6) Explicit unit config PATCH with taken slug -> 409 SLUG_ALREADY_EXISTS
    unit_dup = client.patch(
        f"/api/reejudge/v1/admin/problems/{p1.id}/config/",
        {"slug": "durasi-video"},
        format="json",
    )
    assert unit_dup.status_code == 409
    assert unit_dup.data["error"]["code"] == "SLUG_ALREADY_EXISTS"

    # 7) Linking unit to b1 syncs canonical slug, and renaming b1 propagates to linked unit
    linked = client.post(
        f"/api/reejudge/v1/admin/problems/{p1.id}/attach-bank-problem/",
        {"bank_problem_id": b1_id, "mode": "LINK"},
        format="json",
    )
    assert linked.status_code == 200
    assert linked.data["slug"] == "durasi-video"

    renamed = client.patch(
        f"/api/reejudge/v1/admin/bank-problems/{b1_id}/",
        {"slug": "durasi-video-v2"},
        format="json",
    )
    assert renamed.status_code == 200
    cfg_after = client.get(f"/api/reejudge/v1/admin/problems/{p1.id}/config/")
    assert cfg_after.status_code == 200
    assert cfg_after.data["slug"] == "durasi-video-v2"
