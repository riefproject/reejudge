from __future__ import annotations

from django.urls import path

from reejudge.modules.submissions.controllers import (
    AdminCourseSubmissionsController,
    AdminProblemRejudgeController,
    AdminSubmissionRejudgeController,
    CourseMySubmissionsController,
    CustomRunDetailController,
    CustomRunStatusController,
    ProblemCustomRunsController,
    ProblemEditorStateController,
    ProblemSamplesController,
    ProblemSubmissionsController,
    SubmissionStatusController,
)

urlpatterns = [
    path(
        "problems/<int:problem_id>/submissions/",
        ProblemSubmissionsController.as_view(),
        name="reejudge-problem-submissions",
    ),
    path(
        "problems/<int:problem_id>/custom-runs/",
        ProblemCustomRunsController.as_view(),
        name="reejudge-problem-custom-runs",
    ),
    path(
        "problems/<int:problem_id>/samples/",
        ProblemSamplesController.as_view(),
        name="reejudge-problem-samples",
    ),
    path(
        "problems/<int:problem_id>/editor-state/",
        ProblemEditorStateController.as_view(),
        name="reejudge-problem-editor-state",
    ),
    path(
        "submissions/<int:submission_id>/status/",
        SubmissionStatusController.as_view(),
        name="reejudge-submission-status",
    ),
    path(
        "custom-runs/<int:custom_run_id>/status/",
        CustomRunStatusController.as_view(),
        name="reejudge-custom-run-status",
    ),
    path(
        "custom-runs/<int:custom_run_id>/",
        CustomRunDetailController.as_view(),
        name="reejudge-custom-run-detail",
    ),
    path(
        "courses/<str:course_id>/my-submissions/",
        CourseMySubmissionsController.as_view(),
        name="reejudge-course-my-submissions",
    ),
    path(
        "admin/courses/<str:course_id>/submissions/",
        AdminCourseSubmissionsController.as_view(),
        name="reejudge-admin-course-submissions",
    ),
    path(
        "admin/submissions/<int:submission_id>/rejudge/",
        AdminSubmissionRejudgeController.as_view(),
        name="reejudge-admin-submission-rejudge",
    ),
    path(
        "admin/problems/<int:problem_id>/rejudge/",
        AdminProblemRejudgeController.as_view(),
        name="reejudge-admin-problem-rejudge",
    ),
]
