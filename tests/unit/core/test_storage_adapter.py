from __future__ import annotations

from pathlib import Path

from django.core.files.storage import FileSystemStorage

from reejudge.core.storage_adapter import DjangoBundleStorageAdapter


def test_storage_adapter_saves_idempotently_and_reads_exact_bytes(tmp_path: Path) -> None:
    fs_storage = FileSystemStorage(location=str(tmp_path))
    adapter = DjangoBundleStorageAdapter(storage=fs_storage)

    sha = "a" * 64
    original = b"PK\x03\x04dummy-zip-payload"
    first_path = adapter.save_bundle(problem_id=42, sha256=sha, content=original)
    assert first_path == f"reejudge/bundles/42/{sha}.zip"
    assert adapter.exists(first_path) is True

    # Saving again with same SHA-256 must not overwrite existing immutable content.
    second_path = adapter.save_bundle(problem_id=42, sha256=sha, content=b"different-bytes")
    assert second_path == first_path

    with adapter.open_bundle(first_path) as stream:
        assert stream.read() == original
