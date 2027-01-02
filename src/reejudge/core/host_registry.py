from __future__ import annotations

from dataclasses import dataclass

from reejudge.core.interfaces.access_interface import (
    CourseAccessPort,
    StandaloneDjangoAccessAdapter,
)
from reejudge.core.interfaces.identity_interface import (
    DjangoUserIdentityAdapter,
    UserIdentityPort,
)


@dataclass(frozen=True, slots=True)
class HostCapabilitiesDTO:
    """Describes optional host integrations available in the current runtime."""

    host_name: str = "standalone"
    supports_gradebook_sync: bool = False
    supports_problem_directory_sync: bool = False
    supports_subsection_sync: bool = False
    supports_exam_focus_lock: bool = False


_host_capabilities: HostCapabilitiesDTO | None = None
_course_access_adapter: CourseAccessPort | None = None
_user_identity_adapter: UserIdentityPort | None = None


def register_host_capabilities(capabilities: HostCapabilitiesDTO | None) -> None:
    global _host_capabilities
    _host_capabilities = capabilities


def get_host_capabilities() -> HostCapabilitiesDTO:
    if _host_capabilities is not None:
        return _host_capabilities
    return HostCapabilitiesDTO()


def register_course_access_adapter(adapter: CourseAccessPort | None) -> None:
    global _course_access_adapter
    _course_access_adapter = adapter


def get_course_access_adapter() -> CourseAccessPort:
    if _course_access_adapter is not None:
        return _course_access_adapter
    return StandaloneDjangoAccessAdapter()


def register_user_identity_adapter(adapter: UserIdentityPort | None) -> None:
    global _user_identity_adapter
    _user_identity_adapter = adapter


def get_user_identity_adapter() -> UserIdentityPort:
    if _user_identity_adapter is not None:
        return _user_identity_adapter
    return DjangoUserIdentityAdapter()


def reset_host_registry() -> None:
    global _host_capabilities, _course_access_adapter, _user_identity_adapter
    _host_capabilities = None
    _course_access_adapter = None
    _user_identity_adapter = None
