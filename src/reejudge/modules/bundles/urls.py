from __future__ import annotations

from django.urls import path

from reejudge.modules.bundles.controllers import (
    AdminBundleUploadController,
    WorkerBundleDownloadController,
)

urlpatterns = [
    path(
        "admin/problems/<int:problem_id>/bundles/",
        AdminBundleUploadController.as_view(),
        name="reejudge-admin-problem-bundles",
    ),
    path(
        "worker/problems/<int:problem_id>/bundle/<str:sha256>/",
        WorkerBundleDownloadController.as_view(),
        name="reejudge-worker-bundle-download",
    ),
]
