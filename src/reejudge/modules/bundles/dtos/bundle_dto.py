from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ValidatedZipEntry:
    path: str
    size_bytes: int
