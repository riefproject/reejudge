from __future__ import annotations

from enum import Enum
from typing import Final, TypeAlias, TypeGuard, TypeVar

T = TypeVar("T")


class _UnsetType(Enum):
    UNSET = "UNSET"


UNSET: Final = _UnsetType.UNSET
UnsetType: TypeAlias = _UnsetType
MaybeUnset: TypeAlias = T | _UnsetType


def is_set(value: MaybeUnset[T]) -> TypeGuard[T]:
    return value is not UNSET
