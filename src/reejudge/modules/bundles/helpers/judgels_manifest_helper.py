from __future__ import annotations

import hashlib
import io
import json
import math
import re
import zipfile
from typing import Any

from reejudge.core.enums import LanguageCode, ProblemGradingType
from reejudge.core.errors.exceptions import InvalidZipArchiveError

_SAMPLE_RE = re.compile(r"^[A-Za-z0-9_-]+_sample_0*(?P<idx>[1-9]\d*)\.(?P<ext>in|out)$")
_SUBTASK_RE = re.compile(
    r"^[A-Za-z0-9_-]+_0*(?P<subtask>[1-9]\d*)_0*(?P<idx>[1-9]\d*)\.(?P<ext>in|out)$"
)
_BATCH_RE = re.compile(r"^[A-Za-z0-9_-]+_0*(?P<idx>[1-9]\d*)\.(?P<ext>in|out)$")
_SCORER_LANGUAGES: dict[str, str] = {
    "scorer.cpp": LanguageCode.CPP20.value,
    "helpers/scorer.cpp": LanguageCode.CPP20.value,
    "scorer.py": LanguageCode.PY312.value,
    "helpers/scorer.py": LanguageCode.PY312.value,
}
_COMMUNICATOR_LANGUAGES: dict[str, str] = {
    "communicator.cpp": LanguageCode.CPP20.value,
    "helpers/communicator.cpp": LanguageCode.CPP20.value,
    "communicator.py": LanguageCode.PY312.value,
    "helpers/communicator.py": LanguageCode.PY312.value,
}
_GRADER_DIR_TO_LANGUAGE: dict[str, str] = {lang.value.lower(): lang.value for lang in LanguageCode}
_MODE_TABLE: dict[tuple[str, bool], str] = {
    (ProblemGradingType.BATCH.value, False): "BATCH",
    (ProblemGradingType.BATCH.value, True): "BATCH_WITH_SUBTASKS",
    (ProblemGradingType.OUTPUT_ONLY.value, False): "OUTPUT_ONLY",
    (ProblemGradingType.OUTPUT_ONLY.value, True): "OUTPUT_ONLY_WITH_SUBTASKS",
    (ProblemGradingType.FUNCTIONAL.value, False): "FUNCTIONAL",
    (ProblemGradingType.FUNCTIONAL.value, True): "FUNCTIONAL_WITH_SUBTASKS",
    (ProblemGradingType.INTERACTIVE.value, False): "INTERACTIVE",
    (ProblemGradingType.INTERACTIVE.value, True): "INTERACTIVE_WITH_SUBTASKS",
}
MANIFEST_FILENAME = "manifest.json"
_DETERMINISTIC_ZIP_TIME = (2020, 1, 1, 0, 0, 0)


def _classify_testcase(path: str) -> tuple[int, int, str] | None:
    parts = path.split("/")
    if len(parts) == 1:
        filename = parts[0]
    elif len(parts) == 2 and parts[0] == "testdata":
        filename = parts[1]
    else:
        return None
    if not filename.endswith((".in", ".out")):
        return None

    if m := _SAMPLE_RE.match(filename):
        return (0, int(m.group("idx")), m.group("ext"))
    if m := _SUBTASK_RE.match(filename):
        return (int(m.group("subtask")), int(m.group("idx")), m.group("ext"))
    if m := _BATCH_RE.match(filename):
        return (-1, int(m.group("idx")), m.group("ext"))
    raise InvalidZipArchiveError("Test case filename is not recognized.", details={"entry": path})


def _detect_helper_program(
    entries: list[str],
    language_map: dict[str, str],
    error_message: str,
    detail_key: str,
) -> dict[str, str] | None:
    found = [p for p in sorted(entries) if p in language_map]
    if len(found) > 1:
        raise InvalidZipArchiveError(error_message, details={detail_key: found})
    return {"path": found[0], "language": language_map[found[0]]} if found else None


def _detect_graders(entries: list[str]) -> dict[str, list[str]]:
    graders: dict[str, list[str]] = {}
    for path in sorted(entries):
        parts = path.split("/")
        if len(parts) >= 3 and parts[0] == "grader":
            lang_code = _GRADER_DIR_TO_LANGUAGE.get(parts[1].lower())
            if lang_code is not None:
                graders.setdefault(lang_code, []).append(path)
    return graders


def _build_subtasks(
    subtask_ids: list[int],
    subtask_points: dict[int, float] | None,
) -> list[dict[str, Any]]:
    if subtask_points is None:
        base = round(100.0 / len(subtask_ids), 2)
        last_pts = round(100.0 - base * (len(subtask_ids) - 1), 2)
        return [
            {"id": sid, "points": last_pts if i == len(subtask_ids) - 1 else base}
            for i, sid in enumerate(subtask_ids)
        ]

    subtasks: list[dict[str, Any]] = []
    for sid in subtask_ids:
        pts = subtask_points.get(sid)
        if pts is None or not math.isfinite(pts) or pts < 0.0:
            raise InvalidZipArchiveError("Invalid subtask points.", details={"subtask_id": sid})
        subtasks.append({"id": sid, "points": float(pts)})
    if sum(st["points"] for st in subtasks) <= 0.0:
        raise InvalidZipArchiveError("Sum of subtask points must be greater than 0.")
    return subtasks


def _validate_testcase_pairs(
    grouped: dict[int, dict[int, dict[str, str]]],
    *,
    allow_missing_output: bool,
) -> None:
    for gid, cases in grouped.items():
        for idx, pair in cases.items():
            if "in" not in pair or (not allow_missing_output and "out" not in pair):
                raise InvalidZipArchiveError(
                    "Unmatched .in/.out test case.",
                    details={"group_id": gid, "case_index": idx},
                )


def build_judgels_manifest(
    entries: list[str],
    subtask_points: dict[int, float] | None = None,
    *,
    grading_type: str = ProblemGradingType.BATCH.value,
    allow_incomplete_testcases: bool = False,
    allow_empty_official: bool = False,
    require_grading_files: bool = True,
) -> dict[str, Any]:
    grouped: dict[int, dict[int, dict[str, str]]] = {}
    for path in entries:
        classified = _classify_testcase(path)
        if classified is None:
            continue
        gid, idx, ext = classified
        pair = grouped.setdefault(gid, {}).setdefault(idx, {})
        if ext in pair:
            raise InvalidZipArchiveError("Duplicate test case index.", details={"entry": path})
        pair[ext] = path

    scorer = _detect_helper_program(
        entries, _SCORER_LANGUAGES, "Multiple custom scorers found.", "scorers"
    )
    communicator = _detect_helper_program(
        entries, _COMMUNICATOR_LANGUAGES, "Multiple communicators found.", "communicators"
    )
    graders = _detect_graders(entries)
    allow_missing_output = (
        grading_type == ProblemGradingType.OUTPUT_ONLY.value and scorer is not None
    ) or grading_type == ProblemGradingType.INTERACTIVE.value
    if allow_incomplete_testcases:
        grouped = {
            gid: {
                idx: pair
                for idx, pair in cases.items()
                if "in" in pair and ("out" in pair or allow_missing_output)
            }
            for gid, cases in grouped.items()
        }
        grouped = {gid: cases for gid, cases in grouped.items() if cases}
    else:
        _validate_testcase_pairs(grouped, allow_missing_output=allow_missing_output)

    if (
        require_grading_files
        and grading_type == ProblemGradingType.FUNCTIONAL.value
        and not graders
    ):
        raise InvalidZipArchiveError(
            "Functional problems require grader/<lang>/ files inside the ZIP archive."
        )
    if (
        require_grading_files
        and grading_type == ProblemGradingType.INTERACTIVE.value
        and communicator is None
    ):
        raise InvalidZipArchiveError(
            "Interactive problems require communicator.cpp or communicator.py in the ZIP archive."
        )

    has_batch, subtask_ids = (-1 in grouped), sorted(gid for gid in grouped if gid > 0)
    if has_batch and subtask_ids:
        raise InvalidZipArchiveError("Cannot mix non-subtask (-1) and subtask (1..K) test cases.")
    if not has_batch and not subtask_ids and not allow_empty_official:
        raise InvalidZipArchiveError("Archive must contain at least one official test case.")

    test_groups = [
        {
            "id": gid,
            "test_cases": [
                {
                    "case_index": idx,
                    "input": p["in"],
                    "output": p.get("out", ""),
                    "subtask_ids": [gid],
                }
                for idx, p in sorted(grouped[gid].items())
            ],
        }
        for gid in sorted(grouped)
    ]
    mode = _MODE_TABLE.get((grading_type, bool(subtask_ids)), "BATCH")
    return {
        "schema_version": 1,
        "mode": mode,
        "subtasks": _build_subtasks(subtask_ids, subtask_points) if subtask_ids else [],
        "test_groups": test_groups,
        "custom_scorer": scorer,
        "communicator": communicator,
        "graders": graders,
    }


def _extract_program_language(manifest: dict[str, Any], key: str) -> str | None:
    prog = manifest.get(key)
    return str(prog["language"]) if isinstance(prog, dict) and "language" in prog else None


def extract_checker_language(manifest: dict[str, Any]) -> str | None:
    return _extract_program_language(manifest, "custom_scorer")


def extract_communicator_language(manifest: dict[str, Any]) -> str | None:
    return _extract_program_language(manifest, "communicator")


def extract_manifest_subtask_points(manifest: dict[str, Any]) -> dict[int, float] | None:
    raw_subtasks = manifest.get("subtasks")
    if not isinstance(raw_subtasks, list) or not raw_subtasks:
        return None
    points: dict[int, float] = {}
    for item in raw_subtasks:
        if not isinstance(item, dict):
            return None
        try:
            subtask_id = int(item["id"])
            value = float(item["points"])
        except (KeyError, TypeError, ValueError):
            return None
        points[subtask_id] = value
    return points or None


def resolve_applicable_subtask_points(
    base_manifest: dict[str, Any],
    entries: list[str],
) -> dict[int, float] | None:
    points = extract_manifest_subtask_points(base_manifest)
    if points is None:
        return None
    detected_subtasks: set[int] = set()
    for path in entries:
        try:
            classified = _classify_testcase(path)
        except InvalidZipArchiveError:
            return None
        if classified is not None and classified[0] > 0:
            detected_subtasks.add(classified[0])
    if detected_subtasks and not detected_subtasks.issubset(points.keys()):
        return None
    return points


def _dump_deterministic_zip(files: dict[str, bytes]) -> bytes:
    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for name in sorted(files):
            zinfo = zipfile.ZipInfo(filename=name, date_time=_DETERMINISTIC_ZIP_TIME)
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            zinfo.external_attr = 0o644 << 16
            dst.writestr(zinfo, files[name])
    return out_buf.getvalue()


def repack_files_with_manifest(
    files: dict[str, bytes],
    manifest: dict[str, Any],
) -> tuple[bytes, str]:
    packed = {name: data for name, data in files.items() if name != MANIFEST_FILENAME}
    manifest_json = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    packed[MANIFEST_FILENAME] = manifest_json.encode("utf-8")
    bundle_bytes = _dump_deterministic_zip(packed)
    return bundle_bytes, hashlib.sha256(bundle_bytes).hexdigest()


def repack_bundle_with_manifest(
    original_zip_bytes: bytes,
    manifest: dict[str, Any],
) -> tuple[bytes, str]:
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(original_zip_bytes), "r") as src:
        for info in src.infolist():
            name = info.filename.lstrip("/")
            if not info.is_dir() and name != MANIFEST_FILENAME:
                files[name] = src.read(info)
    return repack_files_with_manifest(files, manifest)
