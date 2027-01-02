from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from django.contrib.auth import get_user_model


@dataclass(frozen=True, slots=True)
class UserIdentityDTO:
    user_id: int
    username: str
    display_name: str


class UserIdentityPort(Protocol):
    """Port for resolving user identity metadata from the active host."""

    def get_username(self, user_id: int) -> str: ...

    def resolve_identities(
        self,
        user_ids: set[int],
    ) -> dict[int, UserIdentityDTO]: ...


class DjangoUserIdentityAdapter:
    """Default UserIdentityPort backed by Django's auth user model."""

    def get_username(self, user_id: int) -> str:
        user_model = get_user_model()
        username = (
            user_model.objects.filter(id=user_id).values_list("username", flat=True).first()
        )
        return str(username).strip() if username else ""

    def resolve_identities(
        self,
        user_ids: set[int],
    ) -> dict[int, UserIdentityDTO]:
        if not user_ids:
            return {}
        user_model = get_user_model()
        identities: dict[int, UserIdentityDTO] = {}
        for uid, username, first_name, last_name in user_model.objects.filter(
            id__in=user_ids
        ).values_list("id", "username", "first_name", "last_name"):
            int_uid = int(uid)
            clean_username = str(username or "").strip()
            full_name = f"{str(first_name or '').strip()} {str(last_name or '').strip()}".strip()
            identities[int_uid] = UserIdentityDTO(
                user_id=int_uid,
                username=clean_username,
                display_name=full_name or clean_username,
            )
        return identities
