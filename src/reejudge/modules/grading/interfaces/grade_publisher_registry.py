from __future__ import annotations

from reejudge.modules.grading.interfaces.grade_publisher_interface import GradePublisherPort

_grade_publisher: GradePublisherPort | None = None


def register_grade_publisher(publisher: GradePublisherPort | None) -> None:
    global _grade_publisher
    _grade_publisher = publisher


def get_grade_publisher() -> GradePublisherPort | None:
    return _grade_publisher
