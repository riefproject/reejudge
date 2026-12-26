from __future__ import annotations

from reejudge.modules.submissions.repositories.submission_read_model_repository import (
    SubmissionReadModelRepository,
)


class SubmissionReadModelMetadataSyncAdapter:
    """ProblemMetadataSyncPort adapter propagating problem metadata to oj_submission_read_model."""

    def __init__(
        self,
        read_model_repo: SubmissionReadModelRepository | None = None,
    ) -> None:
        self._read_model_repo = read_model_repo or SubmissionReadModelRepository()

    def sync_problem_metadata(
        self,
        problem_id: int,
        *,
        course_id: str,
        problem_title: str,
        problem_slug: str,
        chapter: str,
        subchapter: str = "",
    ) -> int:
        return self._read_model_repo.sync_problem_metadata(
            problem_id,
            course_id=course_id,
            problem_title=problem_title,
            problem_slug=problem_slug,
            chapter=chapter,
            subchapter=subchapter,
        )
