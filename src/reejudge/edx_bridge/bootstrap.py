from __future__ import annotations

from reejudge.core.host_registry import (
    HostCapabilitiesDTO,
    register_course_access_adapter,
    register_host_capabilities,
    register_user_identity_adapter,
)
from reejudge.edx_bridge.access_adapter import OpenEdxCourseAccessAdapter
from reejudge.edx_bridge.grade_publisher import OpenEdxGradePublisher
from reejudge.edx_bridge.identity_adapter import OpenEdxUserIdentityAdapter
from reejudge.edx_bridge.problem_directory_store import OpenEdxProblemDirectoryStore
from reejudge.edx_bridge.subsection_sync_signals import connect_subsection_sync_signals
from reejudge.edx_bridge.subsection_sync_store import OpenEdxSubsectionSyncStore
from reejudge.modules.contests.interfaces import register_subsection_sync_store
from reejudge.modules.grading.interfaces import register_grade_publisher
from reejudge.modules.problems.interfaces import register_problem_directory_store


def configure_openedx_host_adapters() -> None:
    """Register all Open edX host adapters and capabilities in the composition root."""
    register_course_access_adapter(OpenEdxCourseAccessAdapter())
    register_user_identity_adapter(OpenEdxUserIdentityAdapter())
    register_grade_publisher(OpenEdxGradePublisher())
    register_problem_directory_store(OpenEdxProblemDirectoryStore())
    register_subsection_sync_store(OpenEdxSubsectionSyncStore())
    register_host_capabilities(
        HostCapabilitiesDTO(
            host_name="openedx",
            supports_gradebook_sync=True,
            supports_problem_directory_sync=True,
            supports_subsection_sync=True,
            supports_exam_focus_lock=True,
        )
    )
    connect_subsection_sync_signals()
