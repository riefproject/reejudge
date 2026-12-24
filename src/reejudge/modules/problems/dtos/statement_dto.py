from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CourseHtmlBlockDTO:
    usage_key: str
    display_name: str
    parent_display_name: str
    visible_to_staff_only: bool


@dataclass(frozen=True, slots=True)
class ResolvedStatementDTO:
    usage_key: str
    display_name: str
    html_content: str
    visible_to_staff_only: bool


@dataclass(frozen=True, slots=True)
class HtmlBlockOptionDTO:
    usage_key: str
    display_name: str
    parent_display_name: str
    visible_to_staff_only: bool
    linked_problem_id: int | None = None
    linked_problem_slug: str | None = None
