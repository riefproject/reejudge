from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model

from reejudge.core.host_registry import (
    HostCapabilitiesDTO,
    get_course_access_adapter,
    get_host_capabilities,
    get_user_identity_adapter,
    register_course_access_adapter,
    register_host_capabilities,
    register_user_identity_adapter,
    reset_host_registry,
)
from reejudge.core.interfaces import (
    DjangoUserIdentityAdapter,
    StandaloneDjangoAccessAdapter,
    UserIdentityDTO,
)
from reejudge.edx_bridge.identity_adapter import OpenEdxUserIdentityAdapter
from reejudge.modules.contests.repositories.contest_repository import ContestRepository
from reejudge.modules.problems.models.problem_config_model import ProblemConfig
from reejudge.modules.submissions.models.submission_model import Submission
from reejudge.modules.submissions.models.submission_read_model import SubmissionReadModel
from reejudge.modules.submissions.repositories.submission_read_model_repository import (
    SubmissionReadModelRepository,
)


class _FakeIdentityAdapter:
    def __init__(self, identities: dict[int, UserIdentityDTO]) -> None:
        self._identities = identities

    def get_username(self, user_id: int) -> str:
        item = self._identities.get(user_id)
        return item.username if item is not None else ""

    def resolve_identities(self, user_ids: set[int]) -> dict[int, UserIdentityDTO]:
        return {uid: self._identities[uid] for uid in user_ids if uid in self._identities}


class _FakeAccessAdapter:
    def is_enrolled(self, user: object, course_id: str) -> bool:
        return True

    def is_course_staff(self, user: object, course_id: str) -> bool:
        return False


def test_host_registry_defaults_override_and_reset() -> None:
    try:
        reset_host_registry()
        assert get_host_capabilities() == HostCapabilitiesDTO()
        assert isinstance(get_course_access_adapter(), StandaloneDjangoAccessAdapter)
        assert isinstance(get_user_identity_adapter(), DjangoUserIdentityAdapter)

        custom_caps = HostCapabilitiesDTO(
            host_name="openedx",
            supports_gradebook_sync=True,
            supports_problem_directory_sync=True,
            supports_subsection_sync=True,
            supports_exam_focus_lock=True,
        )
        fake_access = _FakeAccessAdapter()
        fake_identity = _FakeIdentityAdapter({})
        register_host_capabilities(custom_caps)
        register_course_access_adapter(fake_access)
        register_user_identity_adapter(fake_identity)

        assert get_host_capabilities() == custom_caps
        assert get_course_access_adapter() is fake_access
        assert get_user_identity_adapter() is fake_identity

        reset_host_registry()
        assert get_host_capabilities() == HostCapabilitiesDTO()
        assert isinstance(get_course_access_adapter(), StandaloneDjangoAccessAdapter)
        assert isinstance(get_user_identity_adapter(), DjangoUserIdentityAdapter)
    finally:
        reset_host_registry()


@pytest.mark.django_db
def test_django_and_openedx_user_identity_adapters() -> None:
    user_model = get_user_model()
    u1 = user_model.objects.create_user(
        username="alice",
        password="pw",
        first_name="Alice",
        last_name="Wonderland",
    )
    u2 = user_model.objects.create_user(username="bob", password="pw")

    django_adapter = DjangoUserIdentityAdapter()
    assert django_adapter.get_username(u1.id) == "alice"
    assert django_adapter.get_username(999_999) == ""
    assert django_adapter.resolve_identities(set()) == {}

    resolved = django_adapter.resolve_identities({u1.id, u2.id, 999_999})
    assert resolved == {
        u1.id: UserIdentityDTO(user_id=u1.id, username="alice", display_name="Alice Wonderland"),
        u2.id: UserIdentityDTO(user_id=u2.id, username="bob", display_name="bob"),
    }

    edx_adapter = OpenEdxUserIdentityAdapter(
        base_adapter=django_adapter,
        profile_name_loader=lambda uids: {u1.id: "Prof. Alice", u2.id: "   "},
    )
    assert edx_adapter.get_username(u2.id) == "bob"
    edx_resolved = edx_adapter.resolve_identities({u1.id, u2.id})
    assert edx_resolved == {
        u1.id: UserIdentityDTO(user_id=u1.id, username="alice", display_name="Prof. Alice"),
        u2.id: UserIdentityDTO(user_id=u2.id, username="bob", display_name="bob"),
    }

    fallback_adapter = OpenEdxUserIdentityAdapter(base_adapter=django_adapter)
    assert fallback_adapter.resolve_identities({u1.id})[u1.id].display_name == "Alice Wonderland"


@pytest.mark.django_db
def test_repositories_delegate_to_user_identity_port() -> None:
    fake_identity = _FakeIdentityAdapter(
        {
            777: UserIdentityDTO(
                user_id=777,
                username="ext_student",
                display_name="External Student",
            )
        }
    )

    contest_repo = ContestRepository(identity_port=fake_identity)
    assert contest_repo.resolve_participant_identities(set()) == {}
    assert contest_repo.resolve_participant_identities({777, 888}) == {
        777: ("ext_student", "External Student")
    }

    problem = ProblemConfig.objects.create(
        course_id="course-v1:TEST+CS101+2026",
        usage_key="block-v1:TEST+CS101+2026+type@reejudge+block@p1",
        title="Identity Test",
        slug="identity-test",
    )
    submission = Submission.objects.create(
        problem=problem,
        course_id=problem.course_id,
        user_id=777,
        language="CPP20",
    )

    read_model_repo = SubmissionReadModelRepository(identity_port=fake_identity)
    synced = read_model_repo.backfill_for_course(problem.course_id)
    assert synced == 1
    row = SubmissionReadModel.objects.get(submission_id=submission.id)
    assert row.username == "ext_student"
