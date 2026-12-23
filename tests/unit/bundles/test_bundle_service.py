from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.core.files.storage import FileSystemStorage

from reejudge.core.enums import BundleVerificationStatus, LanguageCode
from reejudge.core.errors.exceptions import InvalidPayloadError, ResourceNotFoundError
from reejudge.core.storage_adapter import DjangoBundleStorageAdapter
from reejudge.modules.bundles.dtos import (
    DeleteBundleFileInputDTO,
    UploadBundleFileInputDTO,
    UploadBundleInputDTO,
)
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

    dedup = service.upload_bundle(
        UploadBundleInputDTO(problem_id=problem.id, uploaded_by_user_id=10, archive_bytes=zip_v1)
    )
    assert dedup.id == first.id
    assert dedup.sha256 == first.sha256
    assert dedup.is_active is True
    assert len(bundle_repo.list_for_problem(problem.id)) == 1

    zip_v2 = _make_zip({"add_1.in": b"2 3\n", "add_1.out": b"5\n"})
    second = service.upload_bundle(
        UploadBundleInputDTO(problem_id=problem.id, uploaded_by_user_id=10, archive_bytes=zip_v2)
    )
    assert second.id != first.id
    assert second.sha256 != first.sha256
    assert second.is_active is True
    assert problem_repo.get_by_id(problem.id).active_bundle_id == second.id  # type: ignore[union-attr]
    assert len(bundle_repo.list_for_problem(problem.id)) == 2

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


@pytest.mark.django_db
def test_list_preview_and_download_bundle_files(tmp_path: Path) -> None:
    service, problem_repo, _ = _make_service(tmp_path)
    problem, _ = problem_repo.get_or_create_for_usage_key(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@b4",
        course_id="course-v1:Org+CS101+2026",
        slug="bundle-files",
    )
    bundle = service.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=12,
            archive_bytes=_make_zip(
                {
                    "p_1.in": b"1 2\n",
                    "p_1.out": b"3\n",
                    "binary.bin": b"\x00\xff",
                }
            ),
        )
    )

    listing = service.list_bundle_files(problem.id, bundle.id)
    assert listing.bundle_id == bundle.id
    assert listing.problem_id == problem.id
    assert listing.is_active is True
    categories = {entry.path: entry.category for entry in listing.files}
    assert categories["p_1.in"] == "test_case_input"
    assert categories["p_1.out"] == "test_case_output"
    assert categories["binary.bin"] == "other"
    assert categories["manifest.json"] == "manifest"

    preview = service.get_bundle_file_content(problem.id, bundle.id, "p_1.in")
    assert preview.path == "p_1.in"
    assert preview.encoding == "utf-8"
    assert preview.content == "1 2\n"
    assert preview.is_truncated is False

    binary = service.get_bundle_file_content(problem.id, bundle.id, "binary.bin")
    assert binary.encoding == "base64"
    assert binary.content == "AP8="

    download = service.download_bundle_file(problem.id, bundle.id, "p_1.out")
    assert download.filename == "p_1.out"
    assert download.content == b"3\n"

    with pytest.raises(ResourceNotFoundError):
        service.list_bundle_files(problem.id, 999999)

    with pytest.raises(ResourceNotFoundError):
        service.get_bundle_file_content(problem.id, bundle.id, "../manifest.json")


@pytest.mark.django_db
def test_upload_and_delete_single_bundle_files_creates_new_versions(tmp_path: Path) -> None:
    service, problem_repo, bundle_repo = _make_service(tmp_path)
    problem, _ = problem_repo.get_or_create_for_usage_key(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@b5",
        course_id="course-v1:Org+CS101+2026",
        slug="single-file-editor",
    )
    first = service.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=12,
            archive_bytes=_make_zip({"p_1.in": b"1 2\n", "p_1.out": b"3\n"}),
        )
    )

    with_helper = service.upload_bundle_file(
        UploadBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=first.id,
            uploaded_by_user_id=12,
            path="helpers/extra.txt",
            file_bytes=b"helper notes\n",
        )
    )
    assert with_helper.id != first.id
    assert with_helper.is_active is True
    listing = service.list_bundle_files(problem.id, with_helper.id)
    assert "helpers/extra.txt" in {entry.path for entry in listing.files}
    extra_content = service.get_bundle_file_content(problem.id, with_helper.id, "helpers/extra.txt")
    assert extra_content.content == "helper notes\n"

    removed = service.delete_bundle_file(
        DeleteBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=with_helper.id,
            uploaded_by_user_id=12,
            path="helpers/extra.txt",
        )
    )
    assert removed.id == first.id
    assert removed.is_active is True
    assert problem_repo.get_by_id(problem.id).active_bundle_id == removed.id  # type: ignore[union-attr]
    assert len(bundle_repo.list_for_problem(problem.id)) == 2
    assert "helpers/extra.txt" not in {
        entry.path for entry in service.list_bundle_files(problem.id, removed.id).files
    }

    updated_helper = service.upload_bundle_file(
        UploadBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=removed.id,
            uploaded_by_user_id=12,
            path="helpers/extra.txt",
            file_bytes=b"updated helper notes\n",
        )
    )
    assert updated_helper.id not in (first.id, with_helper.id)
    assert len(bundle_repo.list_for_problem(problem.id)) == 3


@pytest.mark.django_db
def test_upload_single_files_from_scratch_and_subtask_restore(tmp_path: Path) -> None:
    service, problem_repo, _ = _make_service(tmp_path)
    problem, _ = problem_repo.get_or_create_for_usage_key(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@b7",
        course_id="course-v1:Org+CS101+2026",
        slug="from-scratch",
    )

    first_draft = service.upload_bundle_file(
        UploadBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=None,
            uploaded_by_user_id=12,
            path="p_1_1.in",
            file_bytes=b"1 2\n",
        )
    )
    assert first_draft.verification_status == BundleVerificationStatus.FAILED.value
    assert first_draft.is_active is False

    completed = service.upload_bundle_file(
        UploadBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=None,
            uploaded_by_user_id=12,
            path="p_1_1.out",
            file_bytes=b"3\n",
        )
    )
    assert completed.verification_status == BundleVerificationStatus.READY.value
    assert completed.is_active is True
    assert problem_repo.get_by_id(problem.id).active_bundle_id == completed.id  # type: ignore[union-attr]

    # Adding a new subtask via single-file upload should auto-adjust subtask points cleanly.
    with_sub2_in = service.upload_bundle_file(
        UploadBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=completed.id,
            uploaded_by_user_id=12,
            path="p_2_1.in",
            file_bytes=b"5 6\n",
        )
    )
    with_sub2 = service.upload_bundle_file(
        UploadBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=with_sub2_in.id,
            uploaded_by_user_id=12,
            path="p_2_1.out",
            file_bytes=b"11\n",
        )
    )
    assert with_sub2.verification_status == BundleVerificationStatus.READY.value
    assert len(with_sub2.manifest_json["subtasks"]) == 2


@pytest.mark.django_db
def test_deleting_required_testcase_file_creates_draft_until_collection_is_valid(
    tmp_path: Path,
) -> None:
    service, problem_repo, _ = _make_service(tmp_path)
    problem, _ = problem_repo.get_or_create_for_usage_key(
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@b6",
        course_id="course-v1:Org+CS101+2026",
        slug="draft-editing",
    )
    active = service.upload_bundle(
        UploadBundleInputDTO(
            problem_id=problem.id,
            uploaded_by_user_id=12,
            archive_bytes=_make_zip({"p_1.in": b"1 2\n", "p_1.out": b"3\n"}),
        )
    )

    draft = service.delete_bundle_file(
        DeleteBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=active.id,
            uploaded_by_user_id=12,
            path="p_1.out",
        )
    )
    assert draft.id != active.id
    assert draft.verification_status == BundleVerificationStatus.FAILED.value
    assert draft.verification_log is not None
    assert draft.is_active is False
    assert problem_repo.get_by_id(problem.id).active_bundle_id == active.id  # type: ignore[union-attr]
    assert "p_1.out" not in {
        entry.path for entry in service.list_bundle_files(problem.id, draft.id).files
    }

    restored = service.upload_bundle_file(
        UploadBundleFileInputDTO(
            problem_id=problem.id,
            bundle_id=draft.id,
            uploaded_by_user_id=12,
            path="p_1.out",
            file_bytes=b"3\n",
        )
    )
    assert restored.verification_status == BundleVerificationStatus.READY.value
    assert restored.is_active is True
    assert problem_repo.get_by_id(problem.id).active_bundle_id == restored.id  # type: ignore[union-attr]
