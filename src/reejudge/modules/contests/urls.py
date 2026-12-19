from __future__ import annotations

from django.urls import path

from reejudge.modules.contests.controllers import (
    AdminContestDetailController,
    AdminCourseContestCreateController,
    ContestLeaderboardController,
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
        "courses/<str:course_id>/contests/",
        CourseContestsListController.as_view(),
        name="reejudge-course-contests",
    ),
    path(
        "courses/<str:course_id>/contests/<int:contest_id>/leaderboard/",
        ContestLeaderboardController.as_view(),
        name="reejudge-contest-leaderboard",
    ),
]
