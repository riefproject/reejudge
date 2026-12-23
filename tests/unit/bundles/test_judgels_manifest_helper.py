from __future__ import annotations

import io
import json
import zipfile

import pytest

from reejudge.core.errors.exceptions import InvalidZipArchiveError
from reejudge.modules.bundles.helpers import (
    build_judgels_manifest,
    repack_bundle_with_manifest,
)


def _make_zip(entries: dict[str, bytes], date_time: tuple[int, int, int, int, int, int]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name, date_time=date_time)
            zf.writestr(info, data)
    return buf.getvalue()


def test_build_manifest_batch_mode_with_samples_and_numeric_sorting() -> None:
    entries = [
        "testdata/sum_sample_1.in",
        "testdata/sum_sample_1.out",
        "testdata/sum_10.in",
        "testdata/sum_10.out",
        "testdata/sum_2.in",
        "testdata/sum_2.out",
        "testdata/sum_1.in",
        "testdata/sum_1.out",
    ]
    manifest = build_judgels_manifest(entries)

    assert manifest["schema_version"] == 1
    assert manifest["mode"] == "BATCH"
    assert manifest["subtasks"] == []
    assert manifest["custom_scorer"] is None
    assert [g["id"] for g in manifest["test_groups"]] == [-1, 0]

    batch_group = manifest["test_groups"][0]
    assert [tc["case_index"] for tc in batch_group["test_cases"]] == [1, 2, 10]
    assert batch_group["test_cases"][0]["input"] == "testdata/sum_1.in"
    assert batch_group["test_cases"][0]["output"] == "testdata/sum_1.out"


def test_build_manifest_subtask_mode_with_numeric_order_and_points() -> None:
    entries = [
        "prob_sample_1.in",
        "prob_sample_1.out",
        "prob_1_1.in",
        "prob_1_1.out",
        "prob_1_10.in",
        "prob_1_10.out",
        "prob_1_2.in",
        "prob_1_2.out",
        "prob_2_1.in",
        "prob_2_1.out",
    ]
    manifest = build_judgels_manifest(entries, subtask_points={1: 30.0, 2: 70.0})

    assert manifest["mode"] == "BATCH_WITH_SUBTASKS"
    assert manifest["subtasks"] == [{"id": 1, "points": 30.0}, {"id": 2, "points": 70.0}]
    assert [g["id"] for g in manifest["test_groups"]] == [0, 1, 2]
    assert [tc["case_index"] for tc in manifest["test_groups"][1]["test_cases"]] == [1, 2, 10]


def test_build_manifest_default_subtask_points_sum_to_100() -> None:
    entries = [
        "p_1_1.in",
        "p_1_1.out",
        "p_2_1.in",
        "p_2_1.out",
        "p_3_1.in",
        "p_3_1.out",
    ]
    manifest = build_judgels_manifest(entries)
    total = sum(st["points"] for st in manifest["subtasks"])
    assert total == pytest.approx(100.0)


@pytest.mark.parametrize(
    ("scorer_path", "expected_lang"),
    [
        ("scorer.cpp", "CPP20"),
        ("helpers/scorer.cpp", "CPP20"),
        ("scorer.py", "PY312"),
        ("helpers/scorer.py", "PY312"),
    ],
)
def test_build_manifest_detects_custom_scorer(scorer_path: str, expected_lang: str) -> None:
    entries = ["p_1.in", "p_1.out", scorer_path]
    manifest = build_judgels_manifest(entries)
    assert manifest["custom_scorer"] == {"path": scorer_path, "language": expected_lang}


@pytest.mark.parametrize(
    "bad_entries",
    [
        ["p_1.in"],
        ["p_1.out"],
        ["p_sample_1.in", "p_sample_1.out"],
        ["p_1.in", "p_1.out", "p_1_1.in", "p_1_1.out"],
        ["p_1.in", "p_1.out", "scorer.cpp", "scorer.py"],
        ["invalid_name.in", "invalid_name.out"],
    ],
)
def test_build_manifest_rejects_invalid_structures(bad_entries: list[str]) -> None:
    with pytest.raises(InvalidZipArchiveError):
        build_judgels_manifest(bad_entries)


def test_build_manifest_rejects_non_positive_subtask_points() -> None:
    entries = ["p_1_1.in", "p_1_1.out", "p_2_1.in", "p_2_1.out"]
    with pytest.raises(InvalidZipArchiveError):
        build_judgels_manifest(entries, subtask_points={1: 0.0, 2: 0.0})


def test_build_manifest_can_skip_incomplete_testcase_pairs_while_editing() -> None:
    manifest = build_judgels_manifest(
        ["p_1_1.in", "p_2_1.in", "p_2_1.out"],
        allow_incomplete_testcases=True,
    )
    assert [group["id"] for group in manifest["test_groups"]] == [2]
    assert manifest["subtasks"][0]["id"] == 2
    with pytest.raises(InvalidZipArchiveError):
        build_judgels_manifest(["p_1_1.in"], allow_incomplete_testcases=True)
    draft = build_judgels_manifest(
        [],
        allow_incomplete_testcases=True,
        allow_empty_official=True,
        require_grading_files=False,
    )
    assert draft["test_groups"] == []
    assert draft["subtasks"] == []


def test_repack_bundle_with_manifest_is_sha256_deterministic() -> None:
    files = {"testdata/p_1.in": b"5\n", "testdata/p_1.out": b"25\n"}
    manifest = build_judgels_manifest(list(files.keys()))

    zip_a = _make_zip(files, date_time=(2024, 1, 1, 12, 0, 0))
    zip_b = _make_zip(
        dict(reversed(list(files.items()))),
        date_time=(2026, 6, 15, 8, 30, 0),
    )

    packed_a, sha_a = repack_bundle_with_manifest(zip_a, manifest)
    packed_b, sha_b = repack_bundle_with_manifest(zip_b, manifest)

    assert sha_a == sha_b
    assert packed_a == packed_b
    assert len(sha_a) == 64

    with zipfile.ZipFile(io.BytesIO(packed_a), "r") as zf:
        assert "manifest.json" in zf.namelist()
        embedded = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert embedded == manifest


def test_build_manifest_supports_output_only_and_functional_graders() -> None:
    out_only = build_judgels_manifest(
        ["p_1.in", "p_2.in", "scorer.py"],
        grading_type="OUTPUT_ONLY",
    )
    assert out_only["mode"] == "OUTPUT_ONLY"
    assert out_only["test_groups"][0]["test_cases"][0]["output"] == ""

    with pytest.raises(InvalidZipArchiveError):
        build_judgels_manifest(["p_1.in"], grading_type="OUTPUT_ONLY")

    func = build_judgels_manifest(
        [
            "p_1_1.in",
            "p_1_1.out",
            "grader/cpp20/problem.h",
            "grader/cpp20/grader.cpp",
            "grader/py312/grader.py",
        ],
        grading_type="FUNCTIONAL",
    )
    assert func["mode"] == "FUNCTIONAL_WITH_SUBTASKS"
    assert func["graders"] == {
        "CPP20": ["grader/cpp20/grader.cpp", "grader/cpp20/problem.h"],
        "PY312": ["grader/py312/grader.py"],
    }

    with pytest.raises(InvalidZipArchiveError):
        build_judgels_manifest(["p_1.in", "p_1.out"], grading_type="FUNCTIONAL")


def test_build_manifest_detects_interactive_communicators() -> None:
    inter = build_judgels_manifest(
        ["p_1.in", "helpers/communicator.cpp"],
        grading_type="INTERACTIVE",
    )
    assert inter["mode"] == "INTERACTIVE"
    assert inter["communicator"] == {"path": "helpers/communicator.cpp", "language": "CPP20"}
    assert inter["test_groups"][0]["test_cases"][0]["output"] == ""

    inter_sub = build_judgels_manifest(
        ["p_1_1.in", "communicator.py"],
        grading_type="INTERACTIVE",
    )
    assert inter_sub["mode"] == "INTERACTIVE_WITH_SUBTASKS"
    assert inter_sub["communicator"] == {"path": "communicator.py", "language": "PY312"}

    with pytest.raises(InvalidZipArchiveError):
        build_judgels_manifest(["p_1.in"], grading_type="INTERACTIVE")
