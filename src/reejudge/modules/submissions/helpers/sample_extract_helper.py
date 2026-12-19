from __future__ import annotations

import io
import zipfile
from typing import Any

_SAMPLE_GROUP_ID = 0


def extract_sample_testcases(
    zip_bytes: bytes,
    manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    sample_cases: list[dict[str, Any]] = []
    test_groups = manifest.get("test_groups", [])
    if not isinstance(test_groups, list):
        return []

    raw_cases: list[dict[str, Any]] = []
    for group in test_groups:
        if isinstance(group, dict) and group.get("id") == _SAMPLE_GROUP_ID:
            cases = group.get("test_cases", [])
            if isinstance(cases, list):
                raw_cases.extend(c for c in cases if isinstance(c, dict))

    if not raw_cases:
        return []

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for case in sorted(raw_cases, key=lambda c: int(c.get("case_index", 0))):
            in_path = str(case.get("input", ""))
            out_path = str(case.get("output", ""))
            if not in_path or not out_path:
                continue
            sample_cases.append(
                {
                    "case_index": int(case.get("case_index", 0)),
                    "input": zf.read(in_path).decode("utf-8", errors="replace"),
                    "output": zf.read(out_path).decode("utf-8", errors="replace"),
                }
            )
    return sample_cases
