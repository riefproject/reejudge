from __future__ import annotations

from collections.abc import Sequence

from reejudge.core.enums import StatementLinkStatus
from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.modules.problems.dtos.problem_config_dto import ProblemConfigDTO
from reejudge.modules.problems.dtos.statement_dto import (
    CourseHtmlBlockDTO,
    HtmlBlockOptionDTO,
    ResolvedStatementDTO,
)

MAX_STATEMENT_USAGE_KEY_LEN = 255


def normalize_statement_usage_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    normalized = raw.strip()
    if not normalized:
        return None
    if len(normalized) > MAX_STATEMENT_USAGE_KEY_LEN:
        raise InvalidPayloadError(
            f"statement_usage_key must be at most {MAX_STATEMENT_USAGE_KEY_LEN} characters.",
            details={"field": "statement_usage_key"},
        )
    return normalized


def resolve_statement_state(
    statement_usage_key: str | None,
    resolved: ResolvedStatementDTO | None,
) -> tuple[str, str | None]:
    if not statement_usage_key:
        return StatementLinkStatus.UNLINKED.value, None
    if resolved is None:
        return StatementLinkStatus.MISSING.value, None
    return StatementLinkStatus.LINKED.value, resolved.html_content


def merge_html_block_options(
    blocks: Sequence[CourseHtmlBlockDTO],
    course_problems: Sequence[ProblemConfigDTO],
) -> list[HtmlBlockOptionDTO]:
    linked_by_key = {
        problem.statement_usage_key: problem
        for problem in course_problems
        if problem.statement_usage_key
    }
    options = [
        HtmlBlockOptionDTO(
            usage_key=block.usage_key,
            display_name=block.display_name,
            parent_display_name=block.parent_display_name,
            visible_to_staff_only=block.visible_to_staff_only,
            linked_problem_id=(
                linked.id if (linked := linked_by_key.get(block.usage_key)) is not None else None
            ),
            linked_problem_slug=(linked.slug if linked is not None else None),
        )
        for block in blocks
    ]
    return sorted(
        options,
        key=lambda item: (
            item.parent_display_name.lower(),
            item.display_name.lower(),
            item.usage_key,
        ),
    )
