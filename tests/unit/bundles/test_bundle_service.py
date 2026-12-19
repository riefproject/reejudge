from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.core.files.storage import FileSystemStorage

from reejudge.core.enums import BundleVerificationStatus, LanguageCode
from reejudge.core.errors.exceptions import InvalidPayloadError, ResourceNotFoundError
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos import UploadBundleInputDTO
from reejudge.modules.bundles.repositories import TestcaseBundleRepository
from reejudge.modules.bundles.services import BundleService
from reejudge.modules.problems.repositories import ProblemConfigRepository


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_service(
    tmp_path: Path,
) -> tuple[BundleService, ProblemConfigRepository, TestcaseBundleRepository]:
    problem_repo = ProblemConfigRepository()
    bundle_repo = TestcaseBundleRepository()
    storage = DjangoBundleStorageAdapter(storage=FileSystemStorage(location=str(tmp_path)))
    return BundleService(problem_repo, bundle_repo, storage), problem_repo, bundle_repo


@pytest.mark.django_db
def test_upload_deduplication_versioning_and_download(tmp_path: Path) -> None:
    service, problem_repo, bundle_repo = _make_service(tmp_path)
    problem, _ = problem_repo.get_or_create_for_usage_key(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@b1",
        course_id="course-v1:Org+CS101+2026",
        slug="add-two",
    )

    zip_v1 = _make_zip({"add_1.in": b"1 2\n", "add_1.out": b"3\n"})
    first = service.upload_bundle(
        UploadBundleInputDTO(problem_id=problem.id, uploaded_by_user_id=10, archive_bytes=zip_v1)
    )
    assert first.verification_status == BundleVerificationStatus.READY.value
    assert first.is_active is True
    assert first.checker_language is None
    assert problem_repo.get_by_id(problem.id).active_bundle_id == first.id  # type: ignore[union-attr]

    # Re-uploading identical content deduplicates without creating a second DB row.
    dedup = service.upload_bundle(
        UploadBundleInputDTO(problem_id=problem.id, uploaded_by_user_id=10, archive_bytes=zip_v1)
    )
    assert dedup.id == first.id
    assert dedup.sha256 == first.sha256
    assert dedup.is_active is True
    assert len(bundle_repo.list_for_problem(problem.id)) == 1

    # Uploading a new version activates v2 while preserving v1 immutably.
    zip_v2 = _make_zip({"add_1.in": b"2 3\n", "add_1.out": b"5\n"})
    second = service.upload_bundle(
        UploadBundleInputDTO(problem_id=problem.id, uploaded_by_user_id=10, archive_bytes=zip_v2)
    )
    assert second.id != first.id
    assert second.sha256 != first.sha256
    assert second.is_active is True
    assert problem_repo.get_by_id(problem.id).active_bundle_id == second.id  # type: ignore[union-attr]
    assert len(bundle_repo.list_for_problem(problem.id)) == 2

    # Both v1 and v2 remain downloadable with valid embedded manifest.json.
    for bundle in (first, second):
        dl = service.get_bundle_stream(problem.id, bundle.sha256)
        with dl.stream as stream:
            payload = stream.read()
        assert len(payload) == dl.archive_size_bytes
        with zipfile.ZipFile(io.BytesIO(payload), "r") as zf:
            assert "manifest.json" in zf.namelist()


@pytest.mark.django_db
def test_upload_with_custom_scorer_keeps_previous_active_bundle(tmp_path: Path) -> None:
    service, problem_repo, bundle_repo = _make_service(tmp_path)
    problem, _ = problem_repo.get_or_create_for_usage_key(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@b2",
        course_id="course-v1:Org+CS101+2026",
        slug="custom-check",
    )

    zip_ready = _make_zip({"prob_1.in": b"1\n", "prob_1.out": b"1\n"})
    active_bundle = service.upload_bundle(
        UploadBundleInputDTO(problem_id=problem.id, uploaded_by_user_id=11, archive_bytes=zip_ready)
    )
    assert problem_repo.get_by_id(problem.id).active_bundle_id == active_bundle.id  # type: ignore[union-attr]

    zip_scorer = _make_zip(
        {
            "prob_1.in": b"2\n",
            "prob_1.out": b"2\n",
            "helpers/scorer.cpp": b"int main() { return 0; }\n",
        }
    )
    verifying = service.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=11,
            archive_bytes=zip_scorer,
        )
    )
    assert verifying.verification_status == BundleVerificationStatus.VERIFYING.value
    assert verifying.checker_language == LanguageCode.CPP20.value
    assert verifying.is_active is False
    assert problem_repo.get_by_id(problem.id).active_bundle_id == active_bundle.id  # type: ignore[union-attr]

    updated = bundle_repo.update_verification_status(
        verifying.id,
        status=BundleVerificationStatus.FAILED.value,
        verification_log="compile error",
    )
    assert updated is not None
    assert updated.verification_status == BundleVerificationStatus.FAILED.value
    assert updated.verification_log == "compile error"


@pytest.mark.django_db
def test_upload_and_download_error_cases(tmp_path: Path) -> None:
    service, problem_repo, _ = _make_service(tmp_path)
    problem, _ = problem_repo.get_or_create_for_usage_key(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@b3",
        course_id="course-v1:Org+CS101+2026",
        slug="missing-cases",
    )

    with pytest.raises(ResourceNotFoundError):
        service.upload_bundle(
            UploadBundleInputDTO(
                problem_id=999999,
                uploaded_by_user_id=1,
                archive_bytes=_make_zip({"p_1.in": b"1", "p_1.out": b"1"}),
            )
        )

    with pytest.raises(InvalidPayloadError):
        service.get_bundle_stream(problem.id, "not-a-sha256")

    with pytest.raises(ResourceNotFoundError):
        service.get_bundle_stream(problem.id, "f" * 64)
