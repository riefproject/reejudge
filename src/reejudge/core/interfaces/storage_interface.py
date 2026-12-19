from __future__ import annotations

from typing import BinaryIO, Protocol


class BundleStoragePort(Protocol):
    def save_bundle(self, problem_id: int, sha256: str, content: bytes) -> str: ...

    def open_bundle(self, storage_path: str) -> BinaryIO: ...

    def exists(self, storage_path: str) -> bool: ...
