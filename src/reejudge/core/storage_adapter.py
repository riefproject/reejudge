from __future__ import annotations

from typing import BinaryIO, cast

from django.core.files.base import ContentFile
from django.core.files.storage import Storage, default_storage


class DjangoBundleStorageAdapter:
    def __init__(self, storage: Storage | None = None) -> None:
        self._storage: Storage = storage if storage is not None else default_storage

    @staticmethod
    def build_storage_path(problem_id: int, sha256: str) -> str:
        return f"reejudge/bundles/{problem_id}/{sha256.lower()}.zip"

    def save_bundle(self, problem_id: int, sha256: str, content: bytes) -> str:
        storage_path = self.build_storage_path(problem_id, sha256)
        if not self._storage.exists(storage_path):
            self._storage.save(storage_path, ContentFile(content))
        return storage_path

    def open_bundle(self, storage_path: str) -> BinaryIO:
        return cast(BinaryIO, self._storage.open(storage_path, "rb"))

    def exists(self, storage_path: str) -> bool:
        return bool(self._storage.exists(storage_path))


class DjangoStatementAssetStorageAdapter:
    def __init__(self, storage: Storage | None = None) -> None:
        self._storage: Storage = storage if storage is not None else default_storage

    @staticmethod
    def build_storage_path(bank_problem_id: int, storage_filename: str) -> str:
        return f"reejudge/statements/{bank_problem_id}/{storage_filename}"

    def save_asset(self, bank_problem_id: int, storage_filename: str, content: bytes) -> str:
        storage_path = self.build_storage_path(bank_problem_id, storage_filename)
        if not self._storage.exists(storage_path):
            self._storage.save(storage_path, ContentFile(content))
        return storage_path

    def open_asset(self, storage_path: str) -> BinaryIO:
        return cast(BinaryIO, self._storage.open(storage_path, "rb"))

    def exists(self, storage_path: str) -> bool:
        return bool(self._storage.exists(storage_path))

    def delete_asset(self, storage_path: str) -> None:
        if self._storage.exists(storage_path):
            self._storage.delete(storage_path)
