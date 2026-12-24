from __future__ import annotations

from dataclasses import replace

import pytest

from reejudge.core.enums import StatementLinkStatus
from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.problems.dtos import (
    CourseHtmlBlockDTO,
    ProblemConfigDTO,
    ResolvedStatementDTO,
    UpdateProblemConfigDTO,
)
from reejudge.modules.problems.helpers import (
    merge_html_block_options,
    normalize_statement_usage_key,
    resolve_statement_state,
)
from reejudge.modules.problems.services import ProblemConfigService


class FakeProblemRepo:
    def __init__(self, items: list[ProblemConfigDTO]) -> None:
        self._items = {item.id: item for item in items}

    def get_by_id(self, problem_id: int) -> ProblemConfigDTO | None:
        return self._items.get(problem_id)

    def get_by_usage_key(self, usage_key: str) -> ProblemConfigDTO | None:
        return next((p for p in self._items.values() if p.usage_key == usage_key), None)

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
        now = utc_now()
        created = ProblemConfigDTO(
            id=max(self._items.keys(), default=0) + 1,
            usage_key=usage_key,
            course_id=course_id,
            slug=slug,
            active_bundle_id=None,
            mode="PRACTICE",
            scoring_style="IOI",
            grading_policy="BEST_SCORE",
            checker_type="DIFF",
            float_epsilon=None,
            time_limit_ms=2000,
            memory_limit_kb=262144,
            allowed_languages=("CPP20",),
            max_score=100.0,
            completion_threshold=0.6,
            max_attempts=None,
            allow_custom_run=True,
            show_correctness="ALWAYS",
            due_date=None,
            reject_late_submissions=False,
            created_at=now,
            updated_at=now,
        )
        self._items[created.id] = created
        return created, True

    def list_by_course(self, course_id: str) -> list[ProblemConfigDTO]:
        return [p for p in self._items.values() if p.course_id == course_id]

    def get_by_course_and_statement_usage_key(
        self,
        course_id: str,
        statement_usage_key: str,
    ) -> ProblemConfigDTO | None:
        return next(
            (
                p
                for p in self._items.values()
                if p.course_id == course_id and p.statement_usage_key == statement_usage_key
            ),
            None,
        )

    def update_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
    ) -> ProblemConfigDTO | None:
        item = self._items.get(problem_id)
        if item is None:
            return None
        updated = replace(item, **dto.provided_changes())
        self._items[problem_id] = updated
        return updated

    def set_active_bundle(self, problem_id: int, bundle_id: int) -> None:
        item = self._items.get(problem_id)
        if item is not None:
            self._items[problem_id] = replace(item, active_bundle_id=bundle_id)


class FakeStatementStore:
    def __init__(self, blocks: dict[str, ResolvedStatementDTO]) -> None:
        self._blocks = dict(blocks)
        self.visibility_calls: list[tuple[str, bool, int]] = []

    def list_course_html_blocks(
        self,
        course_id: str,
        *,
        problem_usage_key: str | None = None,
    ) -> list[CourseHtmlBlockDTO]:
        del course_id, problem_usage_key
        return [
            CourseHtmlBlockDTO(
                usage_key=item.usage_key,
                display_name=item.display_name,
                parent_display_name="Unit 1",
                visible_to_staff_only=item.visible_to_staff_only,
            )
            for item in self._blocks.values()
        ]

    def get_html_block(self, usage_key: str) -> ResolvedStatementDTO | None:
        return self._blocks.get(usage_key)

    def set_staff_only_visibility(
        self,
        usage_key: str,
        *,
        visible_to_staff_only: bool,
        actor_user_id: int,
    ) -> bool:
        self.visibility_calls.append((usage_key, visible_to_staff_only, actor_user_id))
        item = self._blocks.get(usage_key)
        if item is None:
            return False
        self._blocks[usage_key] = replace(item, visible_to_staff_only=visible_to_staff_only)
        return True


def _make_problem(problem_id: int, slug: str, statement_key: str | None = None) -> ProblemConfigDTO:
    now = utc_now()
    return ProblemConfigDTO(
        id=problem_id,
        usage_key=f"block-v1:Org+CS101+2026+type@reejudge+block@{slug}",
        course_id="course-v1:Org+CS101+2026",
        slug=slug,
        statement_usage_key=statement_key,
        active_bundle_id=None,
        mode="PRACTICE",
        scoring_style="IOI",
        grading_policy="BEST_SCORE",
        checker_type="DIFF",
        float_epsilon=None,
        time_limit_ms=2000,
        memory_limit_kb=262144,
        allowed_languages=("CPP20",),
        max_score=100.0,
        completion_threshold=0.6,
        max_attempts=None,
        allow_custom_run=True,
        show_correctness="ALWAYS",
        due_date=None,
        reject_late_submissions=False,
        created_at=now,
        updated_at=now,
    )


def test_statement_helpers_normalize_resolve_and_merge() -> None:
    assert normalize_statement_usage_key(None) is None
    assert normalize_statement_usage_key("   ") is None
    assert normalize_statement_usage_key("  block-v1:x  ") == "block-v1:x"

    with pytest.raises(InvalidPayloadError):
        normalize_statement_usage_key("a" * 256)

    assert resolve_statement_state(None, None) == (StatementLinkStatus.UNLINKED.value, None)
    assert resolve_statement_state("block-v1:missing", None) == (
        StatementLinkStatus.MISSING.value,
        None,
    )
    resolved = ResolvedStatementDTO(
        usage_key="block-v1:html1",
        display_name="Statement A",
        html_content="<p>Add two numbers.</p>",
        visible_to_staff_only=True,
    )
    assert resolve_statement_state("block-v1:html1", resolved) == (
        StatementLinkStatus.LINKED.value,
        "<p>Add two numbers.</p>",
    )

    options = merge_html_block_options(
        blocks=[
            CourseHtmlBlockDTO("k2", "B", "Unit 2", False),
            CourseHtmlBlockDTO("k1", "A", "Unit 1", True),
        ],
        course_problems=[_make_problem(10, "a-plus-b", statement_key="k1")],
    )
    assert [opt.usage_key for opt in options] == ["k1", "k2"]
    assert options[0].linked_problem_id == 10
    assert options[0].linked_problem_slug == "a-plus-b"
    assert options[1].linked_problem_id is None


def test_service_links_hides_blocks_and_prevents_duplicates() -> None:
    html_key_1 = "block-v1:Org+CS101+2026+type@html+block@stmt1"
    html_key_2 = "block-v1:Org+CS101+2026+type@html+block@stmt2"
    repo = FakeProblemRepo([_make_problem(1, "p1"), _make_problem(2, "p2")])
    store = FakeStatementStore(
        {
            html_key_1: ResolvedStatementDTO(html_key_1, "Stmt 1", "<p>One</p>", False),
            html_key_2: ResolvedStatementDTO(html_key_2, "Stmt 2", "<p>Two</p>", False),
        }
    )
    service = ProblemConfigService(repository=repo, statement_store=store)

    updated = service.update_admin_config(
        1,
        UpdateProblemConfigDTO(statement_usage_key=html_key_1),
        actor_user_id=7,
    )
    assert updated.statement_usage_key == html_key_1
    assert updated.statement_status == StatementLinkStatus.LINKED.value
    assert updated.statement_html == "<p>One</p>"
    assert store.visibility_calls == [(html_key_1, True, 7)]

    with pytest.raises(InvalidPayloadError) as exc_info:
        service.update_admin_config(
            2,
            UpdateProblemConfigDTO(statement_usage_key=html_key_1),
            actor_user_id=7,
        )
    assert exc_info.value.details["linked_problem_id"] == 1

    # Unlink with restore_statement_visibility=True
    unlinked = service.update_admin_config(
        1,
        UpdateProblemConfigDTO(
            statement_usage_key=None,
            restore_statement_visibility=True,
        ),
        actor_user_id=9,
    )
    assert unlinked.statement_usage_key is None
    assert unlinked.statement_status == StatementLinkStatus.UNLINKED.value
    assert unlinked.statement_html is None
    assert store.visibility_calls[-1] == (html_key_1, False, 9)


def test_service_reports_missing_when_linked_block_deleted() -> None:
    missing_key = "block-v1:Org+CS101+2026+type@html+block@deleted"
    repo = FakeProblemRepo([_make_problem(1, "p1", statement_key=missing_key)])
    store = FakeStatementStore({})
    service = ProblemConfigService(repository=repo, statement_store=store)

    config = service.get_admin_config(1)
    assert config.statement_usage_key == missing_key
    assert config.statement_status == StatementLinkStatus.MISSING.value
    assert config.statement_html is None
