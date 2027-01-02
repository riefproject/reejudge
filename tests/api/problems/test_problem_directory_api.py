from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.modules.problems.dtos import CourseProblemBlockDTO
from reejudge.modules.problems.interfaces import (
    get_problem_directory_store,
    register_problem_directory_store,
)
from reejudge.modules.problems.models import ProblemConfig

COURSE_ID = "course-v1:Polban+ASD1+2027"
OTHER_COURSE_ID = "course-v1:Polban+OTHER+2027"


class _FakeDirectoryStore:
    def __init__(self, blocks: list[CourseProblemBlockDTO]) -> None:
        self._blocks = blocks

    def list_course_problem_blocks(self, course_id: str) -> list[CourseProblemBlockDTO]:
        return [b for b in self._blocks if b.course_id == course_id]

    def get_problem_block_metadata(self, usage_key: str) -> CourseProblemBlockDTO | None:
        return next((b for b in self._blocks if b.usage_key == usage_key), None)


@pytest.mark.django_db
def test_problem_directory_auto_sync_filters_and_manual_sync() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="staff_dir", password="pw", is_staff=True)
    learner = user_model.objects.create_user(username="learner_dir", password="pw", is_staff=False)

    # Problem in another course should never leak into COURSE_ID directory
    ProblemConfig.objects.create(
        usage_key="block-v1:Polban+OTHER+2027+type@reejudge+block@other1",
        course_id=OTHER_COURSE_ID,
        slug="other-slug",
        title="Other Course Problem",
        chapter="Other Chapter",
    )

    studio_blocks = [
        CourseProblemBlockDTO(
            usage_key="block-v1:Polban+ASD1+2027+type@reejudge+block@oj1",
            course_id=COURSE_ID,
            slug="a-plus-b",
            title="Lab 1 - A + B",
            chapter="Pertemuan 1: Pengenalan",
        ),
        CourseProblemBlockDTO(
            usage_key="block-v1:Polban+ASD1+2027+type@reejudge+block@oj2",
            course_id=COURSE_ID,
            slug="durasi-video",
            title="Lab 2 - Hitung Durasi Video",
            chapter="Pertemuan 2: Operator",
        ),
    ]
    fake_store = _FakeDirectoryStore(studio_blocks)

    staff_client = APIClient()
    staff_client.force_authenticate(user=staff)
    learner_client = APIClient()
    learner_client.force_authenticate(user=learner)

    orig_store = get_problem_directory_store()
    register_problem_directory_store(fake_store)
    try:
        # Learner cannot access admin directory or sync
        assert (
            learner_client.get(f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/").status_code
            == 403
        )
        assert (
            learner_client.post(
                f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/sync/"
            ).status_code
            == 403
        )

        # Auto-sync triggers when course directory is empty
        resp = staff_client.get(f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/")
        assert resp.status_code == 200
        assert resp.data["total_count"] == 2
        assert [row["slug"] for row in resp.data["results"]] == ["a-plus-b", "durasi-video"]
        assert resp.data["results"][0]["title"] == "Lab 1 - A + B"
        assert resp.data["results"][0]["chapter"] == "Pertemuan 1: Pengenalan"

        # Combined filters (title + chapter + slug + course + problem_id)
        p2_id = resp.data["results"][1]["problem_id"]
        filtered = staff_client.get(
            f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/",
            {
                "problem_id": p2_id,
                "title": "durasi",
                "course": "ASD1",
                "chapter": "Operator",
                "slug": "video",
            },
        )
        assert filtered.status_code == 200
        assert filtered.data["total_count"] == 1
        assert filtered.data["results"][0]["problem_id"] == p2_id

        # Unified ?search= matches both text columns and numeric problem_id
        search_text = staff_client.get(
            f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/",
            {"search": "pengenalan"},
        )
        assert search_text.status_code == 200
        assert [row["slug"] for row in search_text.data["results"]] == ["a-plus-b"]

        search_id = staff_client.get(
            f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/",
            {"search": str(p2_id)},
        )
        assert search_id.status_code == 200
        assert [row["problem_id"] for row in search_id.data["results"]] == [p2_id]

        # Manual sync picks up renamed title/chapter & new block from Studio
        studio_blocks[0] = CourseProblemBlockDTO(
            usage_key="block-v1:Polban+ASD1+2027+type@reejudge+block@oj1",
            course_id=COURSE_ID,
            slug="a-plus-b",
            title="Lab 1 - A + B (Updated)",
            chapter="Pertemuan 1: Pengenalan",
        )
        studio_blocks.append(
            CourseProblemBlockDTO(
                usage_key="block-v1:Polban+ASD1+2027+type@reejudge+block@oj3",
                course_id=COURSE_ID,
                slug="ekstrak-rgb",
                title="Lab 3 - Ekstrak RGB",
                chapter="Pertemuan 2: Operator",
            )
        )
        sync_resp = staff_client.post(f"/api/reejudge/v1/admin/courses/{COURSE_ID}/problems/sync/")
        assert sync_resp.status_code == 200
        assert sync_resp.data["synced_count"] == 3
        assert sync_resp.data["created_count"] == 1
        assert sync_resp.data["updated_count"] == 1
        assert sync_resp.data["total_problems"] == 3
    finally:
        register_problem_directory_store(orig_store)


@pytest.mark.django_db
def test_admin_my_problems_cross_course_rbac_and_exclude_filter() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="staff_multi", password="pw", is_staff=True)
    learner = user_model.objects.create_user(
        username="learner_multi", password="pw", is_staff=False
    )

    p_asd = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+ASD1+2027+type@reejudge+block@m1",
        course_id=COURSE_ID,
        slug="m1-hello",
        title="Hello ASD",
        chapter="Modul 1",
    )
    p_other = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+OTHER+2027+type@reejudge+block@m2",
        course_id=OTHER_COURSE_ID,
        slug="m2-other",
        title="Other Course Task",
        chapter="Modul 2",
    )

    learner_client = APIClient()
    learner_client.force_authenticate(user=learner)
    assert learner_client.get("/api/reejudge/v1/admin/my-problems/").status_code == 403

    staff_client = APIClient()
    staff_client.force_authenticate(user=staff)

    all_resp = staff_client.get(
        "/api/reejudge/v1/admin/my-problems/",
        {"exclude_problem_id": p_asd.id, "sortBy": "title", "dir": "asc"},
    )
    assert all_resp.status_code == 200
    assert all_resp.data["total_count"] == 1
    assert all_resp.data["results"][0]["problem_id"] == p_other.id
    assert all_resp.data["results"][0]["course_id"] == OTHER_COURSE_ID

    search_resp = staff_client.get(
        "/api/reejudge/v1/admin/my-problems/",
        {"search": "ASD1"},
    )
    assert search_resp.status_code == 200
    assert [r["problem_id"] for r in search_resp.data["results"]] == [p_asd.id]
