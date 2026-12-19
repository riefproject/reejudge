from __future__ import annotations

from django.urls import path

from reejudge.modules.problems.controllers import (
    AdminProblemConfigController,
    ProblemByUsageKeyController,
)

urlpatterns = [
    path(
        "problems/by-usage-key/",
        ProblemByUsageKeyController.as_view(),
        name="reejudge-problem-by-usage-key",
    ),
    path(
        "admin/problems/<int:problem_id>/config/",
        AdminProblemConfigController.as_view(),
        name="reejudge-admin-problem-config",
    ),
]
