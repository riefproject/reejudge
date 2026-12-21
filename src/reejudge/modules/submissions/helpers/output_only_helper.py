from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from reejudge.core.errors.exceptions import InvalidPayloadError, PayloadTooLargeError
from reejudge.modules.bundles.helpers.zip_security_helper import validate_zip_archive

_DETERMINISTIC_ZIP_TIME = (2020, 1, 1, 0, 0, 0)


def extract_output_only_inputs_zip(
    bundle_zip_bytes: bytes,
    manifest: Mapping[str, Any],
) -> bytes:
    input_paths: list[str] = []
    for group in manifest.get("test_groups", []):
        for case in group.get("test_cases", []):
            path = str(case.get("input", "")).strip()
            if path:
                input_paths.append(path)

    out_buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(bundle_zip_bytes), "r") as src,
        zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as dst,
    ):
        for rel_path in sorted(set(input_paths)):
            data = src.read(rel_path)
            filename = PurePosixPath(rel_path).name
            zinfo = zipfile.ZipInfo(filename=filename, date_time=_DETERMINISTIC_ZIP_TIME)
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            zinfo.external_attr = 0o644 << 16
            dst.writestr(zinfo, data)
    return out_buf.getvalue()


def parse_output_only_zip_payload(
    archive_bytes: bytes,
    *,
    max_archive_bytes: int,
    max_extracted_bytes: int,
    max_files: int,
    max_source_bytes: int,
) -> str:
    entries = validate_zip_archive(
        archive_bytes,
        max_archive_bytes=max_archive_bytes,
        max_extracted_bytes=max_extracted_bytes,
        max_files=max_files,
    )
    outputs: dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as src:
        for entry in entries:
            raw_bytes = src.read(entry.path)
            try:
                text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise InvalidPayloadError(
                    "Output files must be valid UTF-8 text.",
                    details={"entry": entry.path},
                ) from exc
            outputs[PurePosixPath(entry.path).name] = text
    return normalize_output_only_json_payload(outputs, max_bytes=max_source_bytes)


def normalize_output_only_json_payload(
    outputs: Mapping[str, object],
    *,
    max_bytes: int,
) -> str:
    if not outputs:
        raise InvalidPayloadError(
            "Output-Only submission must include at least one output entry.",
            details={"field": "outputs"},
        )
    normalized: dict[str, str] = {}
    for key, value in outputs.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(value, str):
            raise InvalidPayloadError(
                "Output-Only entries must map non-empty filenames to strings.",
                details={"field": "outputs"},
            )
        normalized[key.strip()] = value
    encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > max_bytes:
        raise PayloadTooLargeError(
            "Output-Only payload exceeds maximum allowed size.",
            details={"max_bytes": max_bytes},
        )
    return encoded
