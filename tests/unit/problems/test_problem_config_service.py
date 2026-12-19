from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from reejudge.core.enums import (
    CheckerType,
    GradingPolicy,
    LanguageCode,
    ProblemMode,
    ScoringStyle,
    ShowCorrectness,
)
from reejudge.core.errors.exceptions import (
    InvalidLanguageError,
    InvalidPayloadError,
    ResourceNotFoundError,
)
from reejudge.modules.problems.dtos import ProblemConfigDTO, UpdateProblemConfigDTO
from reejudge.modules.problems.services import ProblemConfigService


class InMemoryProblemConfigRepository:
    def __init__(self, items: list[ProblemConfigDTO] | None = None) -> None:
        self._items: dict[int, ProblemConfigDTO] = {item.id: item for item in (items or [])}

    def get_by_id(self, problem_id: int) -> ProblemConfigDTO | None:
        return self._items.get(problem_id)

    def get_by_usage_key(self, usage_key: str) -> ProblemConfigDTO | None:
        for item in self._items.values():
            if item.usage_key == usage_key:
                return item
        return None

    def get_or_create_for_usage_key(
        self,
        *,
        usage_key: str,
        course_id: str,
        slug: str,
    ) -> tuple[ProblemConfigDTO, bool]:
        existing = self.get_by_usage_key(usage_key)
        if existing is not None:
            return existing, False
        now = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
        new_id = max(self._items.keys(), default=0) + 1
        created = _make_config(id=new_id, usage_key=usage_key, course_id=course_id, slug=slug)
        created = replace(created, created_at=now, updated_at=now)
        self._items[new_id] = created
        return created, True

    def list_by_course(self, course_id: str) -> list[ProblemConfigDTO]:
        return [item for item in self._items.values() if item.course_id == course_id]

    def update_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
    ) -> ProblemConfigDTO | None:
        current = self._items.get(problem_id)
        if current is None:
            return None
        changes = {field: getattr(dto, field) for field in dto.provided_fields}
        updated = replace(current, **changes)
        self._items[problem_id] = updated
        return updated


def _make_config(
    *,
    id: int = 1,
    usage_key: str = "block-v1:Org+CS101+2026+type@reejudge+block@p1",
    course_id: str = "course-v1:Org+CS101+2026",
    slug: str = "two-sum",
    checker_type: str = CheckerType.DIFF.value,
    float_epsilon: float | None = None,
) -> ProblemConfigDTO:
    now = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    return ProblemConfigDTO(
        id=id,
        usage_key=usage_key,
        course_id=course_id,
        slug=slug,
        active_bundle_id=None,
        mode=ProblemMode.PRACTICE.value,
        scoring_style=ScoringStyle.IOI.value,
        grading_policy=GradingPolicy.BEST_SCORE.value,
        checker_type=checker_type,
        float_epsilon=float_epsilon,
        time_limit_ms=2000,
        memory_limit_kb=262_144,
        allowed_languages=(
            LanguageCode.C.value,
            LanguageCode.CPP20.value,
            LanguageCode.PY312.value,
        ),
        max_score=100.0,
        completion_threshold=0.6,
        max_attempts=None,
        allow_custom_run=True,
        show_correctness=ShowCorrectness.ALWAYS.value,
        due_date=None,
        reject_late_submissions=False,
        created_at=now,
        updated_at=now,
    )


def test_get_by_usage_key_returns_summary_and_handles_missing() -> None:
    config = _make_config()
    service = ProblemConfigService(repository=InMemoryProblemConfigRepository([config]))

    summary = service.get_by_usage_key(config.usage_key)
    assert summary.problem_id == config.id
    assert summary.has_active_bundle is False
    assert summary.slug == "two-sum"

    with pytest.raises(InvalidPayloadError):
        service.get_by_usage_key("   ")

    with pytest.raises(ResourceNotFoundError):
        service.get_by_usage_key("block-v1:Org+CS101+2026+type@reejudge+block@missing")


def test_update_admin_config_valid_boundaries_succeed() -> None:
    config = _make_config()
    service = ProblemConfigService(repository=InMemoryProblemConfigRepository([config]))

    updated = service.update_admin_config(
        config.id,
        UpdateProblemConfigDTO(
            time_limit_ms=100,
            memory_limit_kb=16_384,
            allowed_languages=(LanguageCode.CPP20.value,),
            completion_threshold=0.0,
            max_score=50.0,
            max_attempts=1,
            checker_type=CheckerType.FLOAT_EPSILON.value,
            float_epsilon=1e-6,
            provided_fields=frozenset(
                {
                    "time_limit_ms",
                    "memory_limit_kb",
                    "allowed_languages",
                    "completion_threshold",
                    "max_score",
                    "max_attempts",
                    "checker_type",
                    "float_epsilon",
                }
            ),
        ),
    )
    assert updated.time_limit_ms == 100
    assert updated.memory_limit_kb == 16_384
    assert updated.float_epsilon == 1e-6

    upper = service.update_admin_config(
        config.id,
        UpdateProblemConfigDTO(
            time_limit_ms=10_000,
            memory_limit_kb=524_288,
            completion_threshold=1.0,
            max_attempts=None,
            provided_fields=frozenset(
                {"time_limit_ms", "memory_limit_kb", "completion_threshold", "max_attempts"}
            ),
        ),
    )
    assert upper.time_limit_ms == 10_000
    assert upper.memory_limit_kb == 524_288
    assert upper.completion_threshold == 1.0
    assert upper.max_attempts is None


@pytest.mark.parametrize(
    ("dto", "expected_exc"),
    [
        (
            UpdateProblemConfigDTO(time_limit_ms=99, provided_fields=frozenset({"time_limit_ms"})),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                time_limit_ms=10_001, provided_fields=frozenset({"time_limit_ms"})
            ),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                memory_limit_kb=16_383, provided_fields=frozenset({"memory_limit_kb"})
            ),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                memory_limit_kb=524_289, provided_fields=frozenset({"memory_limit_kb"})
            ),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                allowed_languages=(), provided_fields=frozenset({"allowed_languages"})
            ),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                allowed_languages=("JAVA",), provided_fields=frozenset({"allowed_languages"})
            ),
            InvalidLanguageError,
        ),
        (
            UpdateProblemConfigDTO(
                completion_threshold=-0.01, provided_fields=frozenset({"completion_threshold"})
            ),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                completion_threshold=1.01, provided_fields=frozenset({"completion_threshold"})
            ),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(max_score=0.0, provided_fields=frozenset({"max_score"})),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(max_attempts=0, provided_fields=frozenset({"max_attempts"})),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(slug="   ", provided_fields=frozenset({"slug"})),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                checker_type=CheckerType.FLOAT_EPSILON.value,
                provided_fields=frozenset({"checker_type"}),
            ),
            InvalidPayloadError,
        ),
        (
            UpdateProblemConfigDTO(
                checker_type=CheckerType.FLOAT_EPSILON.value,
                float_epsilon=0.0,
                provided_fields=frozenset({"checker_type", "float_epsilon"}),
            ),
            InvalidPayloadError,
        ),
    ],
)
def test_update_admin_config_rejects_invalid_values(
    dto: UpdateProblemConfigDTO,
    expected_exc: type[Exception],
) -> None:
    config = _make_config()
    service = ProblemConfigService(repository=InMemoryProblemConfigRepository([config]))

    with pytest.raises(expected_exc):
        service.update_admin_config(config.id, dto)


def test_update_admin_config_rejects_clearing_epsilon_on_float_checker() -> None:
    config = _make_config(
        checker_type=CheckerType.FLOAT_EPSILON.value,
        float_epsilon=1e-5,
    )
    service = ProblemConfigService(repository=InMemoryProblemConfigRepository([config]))

    with pytest.raises(InvalidPayloadError):
        service.update_admin_config(
            config.id,
            UpdateProblemConfigDTO(
                float_epsilon=None,
                provided_fields=frozenset({"float_epsilon"}),
            ),
        )


def test_get_and_update_missing_problem_raise_not_found() -> None:
    service = ProblemConfigService(repository=InMemoryProblemConfigRepository([]))

    with pytest.raises(ResourceNotFoundError):
        service.get_admin_config(999)

    with pytest.raises(ResourceNotFoundError):
        service.update_admin_config(999, UpdateProblemConfigDTO())
