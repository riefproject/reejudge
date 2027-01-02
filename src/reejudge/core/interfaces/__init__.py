from __future__ import annotations

from reejudge.core.interfaces.access_interface import (
    CourseAccessPort,
    StandaloneDjangoAccessAdapter,
)
from reejudge.core.interfaces.broker_interface import JobBrokerPort
from reejudge.core.interfaces.contest_context_interface import (
    ActiveExamBankLockDTO,
    ActiveExamSessionDTO,
    ContestContextResolverPort,
    ExamWindowBlockDTO,
)
from reejudge.core.interfaces.identity_interface import (
    DjangoUserIdentityAdapter,
    UserIdentityDTO,
    UserIdentityPort,
)
from reejudge.core.interfaces.storage_interface import BundleStoragePort

__all__ = [
    "ActiveExamBankLockDTO",
    "ActiveExamSessionDTO",
    "BundleStoragePort",
    "ContestContextResolverPort",
    "CourseAccessPort",
    "DjangoUserIdentityAdapter",
    "ExamWindowBlockDTO",
    "JobBrokerPort",
    "StandaloneDjangoAccessAdapter",
    "UserIdentityDTO",
    "UserIdentityPort",
]
