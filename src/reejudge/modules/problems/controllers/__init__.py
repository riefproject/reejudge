from __future__ import annotations

from reejudge.modules.problems.controllers.bank_problem_controller import (
    AdminBankProblemAssetDeleteController,
    AdminBankProblemAssetsController,
    AdminBankProblemDetailController,
    AdminBankProblemsController,
    AdminPlacementAttachBankProblemController,
    AdminPlacementForkBankProblemController,
    AdminPlacementGradingOverrideController,
    AdminStatementPreviewController,
    BankProblemAssetServeController,
)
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

__all__ = [
    "AdminBankProblemAssetDeleteController",
    "AdminBankProblemAssetsController",
    "AdminBankProblemDetailController",
    "AdminBankProblemsController",
    "AdminCourseProblemsController",
    "AdminCourseProblemsSyncController",
    "AdminMyProblemsController",
    "AdminPlacementAttachBankProblemController",
    "AdminPlacementForkBankProblemController",
    "AdminPlacementGradingOverrideController",
    "AdminProblemAutoPopulateController",
    "AdminProblemConfigController",
    "AdminStatementPreviewController",
    "BankProblemAssetServeController",
    "ProblemByUsageKeyController",
]
