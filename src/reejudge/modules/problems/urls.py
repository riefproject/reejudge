from __future__ import annotations

from django.urls import path

from reejudge.modules.problems.controllers import (
    AdminCourseHtmlBlocksController,
    AdminCourseProblemsController,
    AdminCourseProblemsSyncController,
    AdminMyProblemsController,
    AdminProblemAutoPopulateController,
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
        "admin/my-problems/",
        AdminMyProblemsController.as_view(),
        name="reejudge-admin-my-problems",
    ),
    path(
        "admin/courses/<str:course_id>/problems/",
        AdminCourseProblemsController.as_view(),
        name="reejudge-admin-course-problems",
    ),
    path(
        "admin/courses/<str:course_id>/problems/sync/",
        AdminCourseProblemsSyncController.as_view(),
        name="reejudge-admin-course-problems-sync",
    ),
    path(
        "admin/courses/<str:course_id>/html-blocks/",
        AdminCourseHtmlBlocksController.as_view(),
        name="reejudge-admin-course-html-blocks",
    ),
    path(
        "admin/problems/<int:problem_id>/config/",
        AdminProblemConfigController.as_view(),
        name="reejudge-admin-problem-config",
    ),
    path(
        "admin/problems/<int:problem_id>/config/auto-populate/",
        AdminProblemAutoPopulateController.as_view(),
        name="reejudge-admin-problem-config-auto-populate",
    ),
]
