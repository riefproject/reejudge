from __future__ import annotations

from reejudge.modules.submissions.controllers.submission_admin_controller import (
    AdminCourseSubmissionsController,
    AdminProblemRejudgeController,
    AdminSubmissionRejudgeController,
)
from reejudge.modules.submissions.controllers.submission_student_controller import (
    CourseMySubmissionsController,
    CustomRunDetailController,
    CustomRunStatusController,
    ProblemCustomRunsController,
    ProblemEditorStateController,
    ProblemOutputOnlyInputsController,
    ProblemSamplesController,
    ProblemSubmissionsController,
    SubmissionDetailController,
    SubmissionStatusController,
)

__all__ = [
    "AdminCourseSubmissionsController",
    "AdminProblemRejudgeController",
    "AdminSubmissionRejudgeController",
    "CourseMySubmissionsController",
    "CustomRunDetailController",
    "CustomRunStatusController",
    "ProblemCustomRunsController",
    "ProblemEditorStateController",
    "ProblemOutputOnlyInputsController",
    "ProblemSamplesController",
    "ProblemSubmissionsController",
    "SubmissionDetailController",
    "SubmissionStatusController",
]
