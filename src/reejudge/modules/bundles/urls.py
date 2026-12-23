from __future__ import annotations

from django.urls import path

from reejudge.modules.bundles.controllers import (
    AdminBundleFileContentController,
    AdminBundleFileDownloadController,
    AdminBundleFilesController,
    AdminBundleUploadController,
    AdminProblemCopyFromController,
    AdminProblemFilesController,
    WorkerBundleDownloadController,
)

urlpatterns = [
    path(
        "admin/problems/<int:problem_id>/bundles/",
        AdminBundleUploadController.as_view(),
        name="reejudge-admin-problem-bundles",
    ),
    path(
        "admin/problems/<int:problem_id>/files/",
        AdminProblemFilesController.as_view(),
        name="reejudge-admin-problem-files",
    ),
    path(
        "admin/problems/<int:problem_id>/bundles/<int:bundle_id>/files/",
        AdminBundleFilesController.as_view(),
        name="reejudge-admin-problem-bundle-files",
    ),
    path(
        "admin/problems/<int:problem_id>/bundles/<int:bundle_id>/files/content/",
        AdminBundleFileContentController.as_view(),
        name="reejudge-admin-problem-bundle-file-content",
    ),
    path(
        "admin/problems/<int:problem_id>/bundles/<int:bundle_id>/files/download/",
        AdminBundleFileDownloadController.as_view(),
        name="reejudge-admin-problem-bundle-file-download",
    ),
    path(
        "admin/problems/<int:problem_id>/copy-from/",
        AdminProblemCopyFromController.as_view(),
        name="reejudge-admin-problem-copy-from",
    ),
    path(
        "worker/problems/<int:problem_id>/bundle/<str:sha256>/",
        WorkerBundleDownloadController.as_view(),
        name="reejudge-worker-bundle-download",
    ),
]
