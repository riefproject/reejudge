from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

COURSE_ID = "course-v1:Polban+ASD1+2027"
OTHER_COURSE_ID = "course-v1:Polban+OTHER+2027"


@pytest.mark.django_db
def test_course_access_returns_caller_flags_with_no_store_cache() -> None:
    user_model = get_user_model()
    global_staff = user_model.objects.create_user(
        username="access_staff", password="pw", is_staff=True
    )
    learner = user_model.objects.create_user(
        username="access_learner", password="pw", is_staff=False
    )
    course_ta = user_model.objects.create_user(username="access_ta", password="pw", is_staff=False)
    outsider = user_model.objects.create_user(
        username="access_outsider", password="pw", is_staff=False
    )

    learner.enrolled_course_ids = {COURSE_ID}
    course_ta.staff_course_ids = {COURSE_ID}
    course_ta.enrolled_course_ids = {COURSE_ID, OTHER_COURSE_ID}
    outsider.enrolled_course_ids = set()

    # Unauthenticated caller is denied
    anon_resp = APIClient().get(f"/api/reejudge/v1/courses/{COURSE_ID}/access/")
    assert anon_resp.status_code in (401, 403)

    # Authenticated non-enrolled outsider is denied (no course enumeration)
    outsider_client = APIClient()
    outsider_client.force_authenticate(user=outsider)
    outsider_resp = outsider_client.get(f"/api/reejudge/v1/courses/{COURSE_ID}/access/")
    assert outsider_resp.status_code == 403

    # Enrolled regular learner sees is_course_staff=False
    learner_client = APIClient()
    learner_client.force_authenticate(user=learner)
    learner_resp = learner_client.get(f"/api/reejudge/v1/courses/{COURSE_ID}/access/")
    assert learner_resp.status_code == 200
    assert learner_resp.data == {
        "course_id": COURSE_ID,
        "is_enrolled": True,
        "is_course_staff": False,
    }
    assert learner_resp["Cache-Control"] == "private, no-store"

    # Per-course staff (Asdos/TA) sees is_course_staff=True only in their staff course
    ta_client = APIClient()
    ta_client.force_authenticate(user=course_ta)
    ta_staff_resp = ta_client.get(f"/api/reejudge/v1/courses/{COURSE_ID}/access/")
    assert ta_staff_resp.status_code == 200
    assert ta_staff_resp.data == {
        "course_id": COURSE_ID,
        "is_enrolled": True,
        "is_course_staff": True,
    }
    assert ta_staff_resp["Cache-Control"] == "private, no-store"

    ta_learner_resp = ta_client.get(f"/api/reejudge/v1/courses/{OTHER_COURSE_ID}/access/")
    assert ta_learner_resp.status_code == 200
    assert ta_learner_resp.data == {
        "course_id": OTHER_COURSE_ID,
        "is_enrolled": True,
        "is_course_staff": False,
    }

    # Global Django staff sees is_course_staff=True
    staff_client = APIClient()
    staff_client.force_authenticate(user=global_staff)
    staff_resp = staff_client.get(f"/api/reejudge/v1/courses/{COURSE_ID}/access/")
    assert staff_resp.status_code == 200
    assert staff_resp.data == {
        "course_id": COURSE_ID,
        "is_enrolled": True,
        "is_course_staff": True,
    }
