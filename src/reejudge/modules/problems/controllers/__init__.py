from __future__ import annotations

from reejudge.modules.problems.controllers.problem_config_controller import (
    AdminProblemAutoPopulateController,
    AdminProblemConfigController,
    ProblemByUsageKeyController,
)
from reejudge.modules.problems.controllers.problem_directory_controller import (
    AdminCourseProblemsController,
    AdminCourseProblemsSyncController,
    AdminMyProblemsController,
)
from reejudge.modules.problems.controllers.problem_statement_controller import (
    AdminCourseHtmlBlocksController,
)

__all__ = [
    "AdminCourseHtmlBlocksController",
    "AdminCourseProblemsController",
    "AdminCourseProblemsSyncController",
    "AdminMyProblemsController",
    "AdminProblemAutoPopulateController",
    "AdminProblemConfigController",
    "ProblemByUsageKeyController",
]
