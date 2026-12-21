from __future__ import annotations

from django.urls import path

from reejudge.modules.contests.controllers import (
    AdminContestDetailController,
    AdminContestLeaderboardExportController,
    AdminContestUnfreezeController,
    AdminCourseContestCreateController,
    ContestLeaderboardController,
    ContestVirtualMeController,
    ContestVirtualStartController,
    CourseContestsListController,
)

urlpatterns = [
    path(
        "admin/courses/<str:course_id>/contests/",
        AdminCourseContestCreateController.as_view(),
        name="reejudge-admin-course-contests",
    ),
    path(
        "admin/contests/<int:contest_id>/",
        AdminContestDetailController.as_view(),
        name="reejudge-admin-contest-detail",
    ),
    path(
        "admin/contests/<int:contest_id>/unfreeze/",
        AdminContestUnfreezeController.as_view(),
        name="reejudge-admin-contest-unfreeze",
    ),
    path(
        "admin/contests/<int:contest_id>/leaderboard/export/",
        AdminContestLeaderboardExportController.as_view(),
        name="reejudge-admin-contest-export",
    ),
    path(
        "courses/<str:course_id>/contests/",
        CourseContestsListController.as_view(),
        name="reejudge-course-contests",
    ),
    path(
        "courses/<str:course_id>/contests/<int:contest_id>/leaderboard/",
        ContestLeaderboardController.as_view(),
        name="reejudge-contest-leaderboard",
    ),
    path(
        "courses/<str:course_id>/contests/<int:contest_id>/virtual/start/",
        ContestVirtualStartController.as_view(),
        name="reejudge-contest-virtual-start",
    ),
    path(
        "courses/<str:course_id>/contests/<int:contest_id>/virtual/me/",
        ContestVirtualMeController.as_view(),
        name="reejudge-contest-virtual-me",
    ),
]
