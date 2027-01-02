from __future__ import annotations

from collections.abc import Callable

from reejudge.core.interfaces.identity_interface import (
    DjangoUserIdentityAdapter,
    UserIdentityDTO,
    UserIdentityPort,
)


def _default_profile_name_loader(user_ids: set[int]) -> dict[int, str]:
    if not user_ids:
        return {}
    try:
        from common.djangoapps.student.models import (  # type: ignore[import-not-found]
            UserProfile,
        )

        return {
            int(uid): str(name or "").strip()
            for uid, name in UserProfile.objects.filter(user_id__in=user_ids).values_list(
                "user_id",
                "name",
            )
        }
    except Exception:
        return {}


class OpenEdxUserIdentityAdapter:
    """UserIdentityPort enriching Django identities with Open edX UserProfile names."""

    def __init__(
        self,
        *,
        base_adapter: UserIdentityPort | None = None,
        profile_name_loader: Callable[[set[int]], dict[int, str]] | None = None,
    ) -> None:
        self._base_adapter: UserIdentityPort = (
            base_adapter if base_adapter is not None else DjangoUserIdentityAdapter()
        )
        self._profile_name_loader = profile_name_loader or _default_profile_name_loader

    def get_username(self, user_id: int) -> str:
        return self._base_adapter.get_username(user_id)

    def resolve_identities(
        self,
        user_ids: set[int],
    ) -> dict[int, UserIdentityDTO]:
        if not user_ids:
            return {}
        base_identities = self._base_adapter.resolve_identities(user_ids)
        if not base_identities:
            return {}
        profile_names = self._profile_name_loader(set(base_identities.keys()))
        enriched: dict[int, UserIdentityDTO] = {}
        for uid, identity in base_identities.items():
            profile_name = str(profile_names.get(uid) or "").strip()
            enriched[uid] = UserIdentityDTO(
                user_id=identity.user_id,
                username=identity.username,
                display_name=profile_name or identity.display_name,
            )
        return enriched
