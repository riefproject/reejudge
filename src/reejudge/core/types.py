from __future__ import annotations

from enum import Enum
from typing import Final, TypeGuard


class _UnsetType(Enum):
    UNSET = "UNSET"


UNSET: Final = _UnsetType.UNSET
type UnsetType = _UnsetType
type MaybeUnset[T] = T | _UnsetType


def is_set[T](value: MaybeUnset[T]) -> TypeGuard[T]:
    return value is not UNSET
