from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.modules.problems.models import ProblemConfig

User = get_user_model()


def _create_problem() -> ProblemConfig:
    return ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@a_plus_b",
        course_id="course-v1:Polban+CS101+2026",
        slug="a-plus-b",
    )


@pytest.mark.django_db
def test_lookup_by_usage_key_endpoints_and_errors() -> None:
    problem = _create_problem()
    learner = User.objects.create_user(username="learner1", password="secret")

    client = APIClient()
    url = "/api/reejudge/v1/problems/by-usage-key/"

    unauth = client.get(url, {"usage_key": problem.usage_key})
    assert unauth.status_code == 403 or unauth.status_code == 401
    assert "error" in unauth.json()

    client.force_authenticate(user=learner)

    ok = client.get(url, {"usage_key": problem.usage_key})
    assert ok.status_code == 200
    body = ok.json()
    assert body["problem_id"] == problem.id
    assert body["slug"] == "a-plus-b"
    assert body["has_active_bundle"] is False

    missing_param = client.get(url)
    assert missing_param.status_code == 400
    assert missing_param.json()["error"]["code"] == "INVALID_PAYLOAD"

    not_found = client.get(url, {"usage_key": "block-v1:Polban+CS101+2026+type@reejudge+block@404"})
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


@pytest.mark.django_db
def test_admin_problem_config_rbac_crud_and_validation() -> None:
    problem = _create_problem()
    learner = User.objects.create_user(username="learner2", password="secret")
    staff = User.objects.create_user(username="staff1", password="secret", is_staff=True)
    url = f"/api/reejudge/v1/admin/problems/{problem.id}/config/"

    client = APIClient()

    client.force_authenticate(user=learner)
    forbidden_get = client.get(url)
    assert forbidden_get.status_code == 403
    assert forbidden_get.json()["error"]["code"] == "PERMISSION_DENIED"

    forbidden_put = client.put(url, {"time_limit_ms": 1500}, format="json")
    assert forbidden_put.status_code == 403
    assert forbidden_put.json()["error"]["code"] == "PERMISSION_DENIED"

    client.force_authenticate(user=staff)

    get_ok = client.get(url)
    assert get_ok.status_code == 200
    assert get_ok.json()["id"] == problem.id
    assert get_ok.json()["time_limit_ms"] == 2000

    put_ok = client.put(
        url,
        {
            "mode": "EXAM",
            "scoring_style": "IOI",
            "checker_type": "FLOAT_EPSILON",
            "float_epsilon": 1e-6,
            "time_limit_ms": 3000,
            "memory_limit_kb": 131072,
            "allowed_languages": ["C", "CPP20"],
            "completion_threshold": 0.75,
            "max_attempts": 5,
            "show_correctness": "PAST_DUE",
        },
        format="json",
    )
    assert put_ok.status_code == 200
    updated = put_ok.json()
    assert updated["mode"] == "EXAM"
    assert updated["checker_type"] == "FLOAT_EPSILON"
    assert updated["float_epsilon"] == 1e-6
    assert updated["time_limit_ms"] == 3000
    assert updated["allowed_languages"] == ["C", "CPP20"]
    assert updated["max_attempts"] == 5

    invalid_lang = client.put(url, {"allowed_languages": ["JAVA"]}, format="json")
    assert invalid_lang.status_code == 400
    assert invalid_lang.json()["error"]["code"] == "INVALID_LANGUAGE"

    invalid_tl = client.put(url, {"time_limit_ms": 10001}, format="json")
    assert invalid_tl.status_code == 400
    assert invalid_tl.json()["error"]["code"] == "INVALID_PAYLOAD"

    missing_epsilon = client.put(
        url,
        {"checker_type": "FLOAT_EPSILON", "float_epsilon": None},
        format="json",
    )
    assert missing_epsilon.status_code == 400
    assert missing_epsilon.json()["error"]["code"] == "INVALID_PAYLOAD"

    not_found = client.get("/api/reejudge/v1/admin/problems/999999/config/")
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


@pytest.mark.django_db
def test_swagger_schema_and_docs_endpoints() -> None:
    client = APIClient()

    schema_resp = client.get("/api/reejudge/v1/schema/")
    assert schema_resp.status_code == 200
    content = schema_resp.content.decode("utf-8")
    assert "/api/reejudge/v1/problems/by-usage-key/" in content
    assert "/api/reejudge/v1/admin/problems/{problem_id}/config/" in content

    docs_resp = client.get("/api/reejudge/v1/docs/")
    assert docs_resp.status_code == 200


@pytest.mark.django_db
def test_admin_problem_config_starter_code_lifecycle_and_validation(
    settings: object,
) -> None:
    settings.REEJUDGE_MAX_SOURCE_BYTES = 64  # type: ignore[attr-defined]
    problem = _create_problem()
    learner = User.objects.create_user(username="learner_sc", password="secret")
    staff = User.objects.create_user(username="staff_sc", password="secret", is_staff=True)
    admin_url = f"/api/reejudge/v1/admin/problems/{problem.id}/config/"
    summary_url = "/api/reejudge/v1/problems/by-usage-key/"

    client = APIClient()
    client.force_authenticate(user=staff)

    put_resp = client.put(
        admin_url,
        {
            "allowed_languages": ["CPP20", "PY312"],
            "starter_code": {
                "C": "/* hidden by allowed_languages */",
                "CPP20": "int main() {}\n",
                "PY312": "print(1)\n",
            },
        },
        format="json",
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["starter_code"] == {
        "C": "/* hidden by allowed_languages */",
        "CPP20": "int main() {}\n",
        "PY312": "print(1)\n",
    }

    # Clear PY312 starter code by sending blank string.
    clear_resp = client.put(
        admin_url,
        {
            "starter_code": {
                "C": "/* hidden by allowed_languages */",
                "CPP20": "int main() {}\n",
                "PY312": "",
            },
        },
        format="json",
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["starter_code"] == {
        "C": "/* hidden by allowed_languages */",
        "CPP20": "int main() {}\n",
    }

    invalid_lang = client.put(
        admin_url,
        {"starter_code": {"KOTLIN": "fun main() {}"}},
        format="json",
    )
    assert invalid_lang.status_code == 400
    assert invalid_lang.json()["error"]["code"] == "INVALID_LANGUAGE"

    oversized = client.put(
        admin_url,
        {"starter_code": {"CPP20": "x" * 65}},
        format="json",
    )
    assert oversized.status_code == 400
    assert oversized.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

    client.force_authenticate(user=learner)
    summary_resp = client.get(summary_url, {"usage_key": problem.usage_key})
    assert summary_resp.status_code == 200
    assert summary_resp.json()["starter_code"] == {"CPP20": "int main() {}\n"}
