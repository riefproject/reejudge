from __future__ import annotations

from reejudge.core.permissions.rbac_permissions import (
    IsCourseStaff,
    IsEnrolledOrStaff,
    IsSubmissionOwnerOrStaff,
)
from reejudge.core.permissions.worker_hmac_permission import IsAuthenticatedWorkerHMAC

__all__ = [
    "IsAuthenticatedWorkerHMAC",
    "IsCourseStaff",
    "IsEnrolledOrStaff",
    "IsSubmissionOwnerOrStaff",
]
