from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.core.pagination import PaginationSpec, parse_pagination_params
from reejudge.modules.problems.models import ProblemConfig

SPEC = PaginationSpec(
    sort_fields={"id": "id", "title": "title", "slug": "slug"},
    default_sort_by="id",
    default_dir="asc",
    default_size=20,
    max_size=50,
    tie_breaker="id",
)


def test_parse_pagination_params_defaults_size_dir_and_single_sort() -> None:
    parsed = parse_pagination_params({}, SPEC)
    assert parsed.page == 1
    assert parsed.size == 20
    assert parsed.sort_by == "id"
    assert parsed.sort_dir == "asc"
    assert parsed.orm_order_by() == ("id",)

    custom = parse_pagination_params(
        {"page": "2", "size": "15", "sortBy": "title", "dir": "DESC"},
        SPEC,
    )
    assert custom.page == 2
    assert custom.size == 15
    assert custom.offset == 15
    assert custom.sort_by == "title"
    assert custom.sort_dir == "desc"
    assert custom.orm_order_by() == ("-title", "-id")

    # Legacy page_size alias still works when size is omitted
    legacy = parse_pagination_params({"page_size": "10"}, SPEC)
    assert legacy.size == 10


def test_parse_pagination_params_rejects_invalid_size_dir_and_multi_sort() -> None:
    with pytest.raises(InvalidPayloadError):
        parse_pagination_params({"size": "0"}, SPEC)
    with pytest.raises(InvalidPayloadError):
        parse_pagination_params({"size": "51"}, SPEC)
    with pytest.raises(InvalidPayloadError):
        parse_pagination_params({"dir": "sideways"}, SPEC)
    with pytest.raises(InvalidPayloadError):
        parse_pagination_params({"sortBy": "unknown_col"}, SPEC)
    # Multi-column comma-separated sorting is explicitly rejected
    with pytest.raises(InvalidPayloadError):
        parse_pagination_params({"sortBy": "title,slug"}, SPEC)


@pytest.mark.django_db
def test_paginate_decorator_sorts_and_paginates_problem_directory_api() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="staff_pag", password="pw", is_staff=True)
    course_id = "course-v1:Polban+PAG+2027"
    ProblemConfig.objects.create(
        usage_key="block-v1:Polban+PAG+2027+type@reejudge+block@b",
        course_id=course_id,
        slug="beta",
        title="Beta Problem",
        chapter="Ch 2",
    )
    ProblemConfig.objects.create(
        usage_key="block-v1:Polban+PAG+2027+type@reejudge+block@a",
        course_id=course_id,
        slug="alpha",
        title="Alpha Problem",
        chapter="Ch 1",
    )
    ProblemConfig.objects.create(
        usage_key="block-v1:Polban+PAG+2027+type@reejudge+block@c",
        course_id=course_id,
        slug="gamma",
        title="Gamma Problem",
        chapter="Ch 3",
    )

    client = APIClient()
    client.force_authenticate(user=staff)

    desc_resp = client.get(
        f"/api/reejudge/v1/admin/courses/{course_id}/problems/",
        {"page": "1", "size": "2", "sortBy": "title", "dir": "desc"},
    )
    assert desc_resp.status_code == 200
    assert desc_resp.data["size"] == 2
    assert desc_resp.data["page_size"] == 2
    assert desc_resp.data["sort_by"] == "title"
    assert desc_resp.data["dir"] == "desc"
    assert desc_resp.data["total_count"] == 3
    assert [row["slug"] for row in desc_resp.data["results"]] == ["gamma", "beta"]

    page2 = client.get(
        f"/api/reejudge/v1/admin/courses/{course_id}/problems/",
        {"page": "2", "size": "2", "sortBy": "title", "dir": "desc"},
    )
    assert page2.status_code == 200
    assert [row["slug"] for row in page2.data["results"]] == ["alpha"]

    bad_sort = client.get(
        f"/api/reejudge/v1/admin/courses/{course_id}/problems/",
        {"sortBy": "title,slug", "dir": "asc"},
    )
    assert bad_sort.status_code == 400
    assert bad_sort.data["error"]["code"] == "INVALID_PAYLOAD"
