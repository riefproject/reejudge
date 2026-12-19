from __future__ import annotations

import pytest

from reejudge.core.enums import LanguageCode, ScoringStyle
from reejudge.modules.problems.dtos import UpdateProblemConfigDTO
from reejudge.modules.problems.repositories import ProblemConfigRepository


@pytest.mark.django_db
def test_repository_create_lookup_list_and_update() -> None:
    repo = ProblemConfigRepository()
    usage_key = "block-v1:Org+CS101+2026+type@reejudge+block@prob1"
    course_id = "course-v1:Org+CS101+2026"

    created_dto, created = repo.get_or_create_for_usage_key(
        usage_key=usage_key,
        course_id=course_id,
        slug="sum-two-numbers",
    )
    assert created is True
    assert created_dto.usage_key == usage_key

    second_dto, created_again = repo.get_or_create_for_usage_key(
        usage_key=usage_key,
        course_id=course_id,
        slug="ignored-on-existing",
    )
    assert created_again is False
    assert second_dto.id == created_dto.id

    fetched_by_id = repo.get_by_id(created_dto.id)
    assert fetched_by_id is not None
    assert fetched_by_id.slug == "sum-two-numbers"

    fetched_by_key = repo.get_by_usage_key(usage_key)
    assert fetched_by_key is not None
    assert fetched_by_key.id == created_dto.id

    course_items = repo.list_by_course(course_id)
    assert [item.id for item in course_items] == [created_dto.id]

    updated = repo.update_config(
        created_dto.id,
        UpdateProblemConfigDTO(
            scoring_style=ScoringStyle.ICPC.value,
            time_limit_ms=3000,
            allowed_languages=(LanguageCode.CPP20.value,),
            max_attempts=5,
            provided_fields=frozenset(
                {"scoring_style", "time_limit_ms", "allowed_languages", "max_attempts"}
            ),
        ),
    )
    assert updated is not None
    assert updated.scoring_style == ScoringStyle.ICPC.value
    assert updated.time_limit_ms == 3000
    assert updated.allowed_languages == (LanguageCode.CPP20.value,)
    assert updated.max_attempts == 5

    assert repo.update_config(999999, UpdateProblemConfigDTO()) is None
