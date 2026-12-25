from __future__ import annotations

import math
from typing import Any

from reejudge.core.enums import LanguageCode, ProblemGradingType, ScoringStyle
from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.core.types import is_set
from reejudge.modules.bundles.helpers.bundle_file_helper import normalize_bundle_entry_path
from reejudge.modules.bundles.helpers.judgels_manifest_helper import (
    _MODE_TABLE,
    _detect_graders,
    build_judgels_manifest,
)
from reejudge.modules.problems.dtos.bank_problem_dto import GradingSpecDTO
from reejudge.modules.problems.dtos.problem_config_dto import (
    AutoPopulatePlanDTO,
    GradingTestCasePlanDTO,
    GradingTestGroupPlanDTO,
    ProblemConfigDTO,
    ProblemGradingPlanDTO,
    UpdateGradingPlanDTO,
)


def extract_grading_plan_from_manifest(manifest: dict[str, Any] | None) -> ProblemGradingPlanDTO:
    if not isinstance(manifest, dict) or not manifest:
        return ProblemGradingPlanDTO()

    groups: list[GradingTestGroupPlanDTO] = []
    for raw_group in manifest.get("test_groups") or []:
        if not isinstance(raw_group, dict):
            continue
        gid = int(raw_group.get("id", -1))
        cases: list[GradingTestCasePlanDTO] = []
        for raw_case in raw_group.get("test_cases") or []:
            if not isinstance(raw_case, dict):
                continue
            raw_sids = raw_case.get("subtask_ids")
            sids = tuple(int(sid) for sid in raw_sids) if isinstance(raw_sids, list) else (gid,)
            cases.append(
                GradingTestCasePlanDTO(
                    input=str(raw_case.get("input", "")),
                    output=str(raw_case.get("output", "")),
                    subtask_ids=sids,
                )
            )
        groups.append(GradingTestGroupPlanDTO(id=gid, test_cases=tuple(cases)))

    raw_subtasks = [st for st in (manifest.get("subtasks") or []) if isinstance(st, dict)]
    raw_subtasks.sort(key=lambda item: int(item.get("id", 0)))
    subtask_points = tuple(float(st.get("points", 0.0)) for st in raw_subtasks)

    scorer = manifest.get("custom_scorer")
    scorer_file = str(scorer["path"]) if isinstance(scorer, dict) and scorer.get("path") else ""
    comm = manifest.get("communicator")
    comm_file = str(comm["path"]) if isinstance(comm, dict) and comm.get("path") else ""

    return ProblemGradingPlanDTO(
        test_data=tuple(groups),
        subtask_points=subtask_points,
        custom_scorer_file=scorer_file,
        communicator_file=comm_file,
    )


def infer_helper_program_language(path: str) -> str:
    lower = path.lower()
    if lower.endswith((".cpp", ".cc", ".cxx")):
        return LanguageCode.CPP20.value
    if lower.endswith(".py"):
        return LanguageCode.PY312.value
    raise InvalidPayloadError(
        "Helper program file must be a .cpp or .py file.",
        details={"path": path},
    )


def _validate_referenced_paths(
    *,
    available_files: set[str],
    test_data: tuple[GradingTestGroupPlanDTO, ...],
    scorer_file: str,
    comm_file: str,
    allow_empty_output: bool,
) -> None:
    missing: set[str] = set()
    for group in test_data:
        for tc in group.test_cases:
            inp = normalize_bundle_entry_path(tc.input.strip())
            out = normalize_bundle_entry_path(tc.output.strip())
            if not inp or inp not in available_files:
                missing.add(tc.input or "<empty input>")
            if out:
                if out not in available_files:
                    missing.add(tc.output)
            elif not allow_empty_output:
                missing.add(f"<empty output for {tc.input}>")
    if scorer_file and scorer_file not in available_files:
        missing.add(scorer_file)
    if comm_file and comm_file not in available_files:
        missing.add(comm_file)
    if missing:
        raise InvalidPayloadError(
            "One or more referenced bundle files do not exist.",
            details={"missing_files": sorted(missing)},
        )


def build_manifest_from_grading_plan(
    *,
    problem: ProblemConfigDTO | GradingSpecDTO,
    available_files: set[str],
    existing_manifest: dict[str, Any],
    plan: UpdateGradingPlanDTO,
) -> tuple[dict[str, Any], bool, bool]:
    current = extract_grading_plan_from_manifest(existing_manifest)
    test_data = plan.test_data if is_set(plan.test_data) else current.test_data
    subtask_points = plan.subtask_points if is_set(plan.subtask_points) else current.subtask_points
    scorer_file = (
        normalize_bundle_entry_path(plan.custom_scorer_file.strip())
        if is_set(plan.custom_scorer_file)
        else current.custom_scorer_file
    )
    comm_file = (
        normalize_bundle_entry_path(plan.communicator_file.strip())
        if is_set(plan.communicator_file)
        else current.communicator_file
    )

    if problem.scoring_style == ScoringStyle.IOI.value and subtask_points:
        for idx, pts in enumerate(subtask_points, start=1):
            if not math.isfinite(pts) or pts < 0.0:
                raise InvalidPayloadError(
                    "Subtask points must be non-negative finite numbers.",
                    details={"subtask_id": idx, "points": pts},
                )
        if sum(subtask_points) <= 0.0:
            raise InvalidPayloadError(
                "Sum of subtask points must be greater than 0.",
                details={"field": "subtask_points"},
            )

    allow_empty_output = problem.grading_type == ProblemGradingType.INTERACTIVE.value or (
        problem.grading_type == ProblemGradingType.OUTPUT_ONLY.value and bool(scorer_file)
    )
    _validate_referenced_paths(
        available_files=available_files,
        test_data=test_data,
        scorer_file=scorer_file,
        comm_file=comm_file,
        allow_empty_output=allow_empty_output,
    )

    custom_scorer = (
        {"path": scorer_file, "language": infer_helper_program_language(scorer_file)}
        if scorer_file
        else None
    )
    communicator = (
        {"path": comm_file, "language": infer_helper_program_language(comm_file)}
        if comm_file
        else None
    )

    has_subtasks = bool(subtask_points) or any(g.id > 0 for g in test_data)
    subtasks_list = [
        {"id": idx, "points": float(pts)} for idx, pts in enumerate(subtask_points, start=1)
    ]
    test_groups = [
        {
            "id": group.id,
            "test_cases": [
                {
                    "case_index": idx,
                    "input": normalize_bundle_entry_path(tc.input.strip()),
                    "output": normalize_bundle_entry_path(tc.output.strip()),
                    "subtask_ids": list(tc.subtask_ids) if tc.subtask_ids else [group.id],
                }
                for idx, tc in enumerate(group.test_cases, start=1)
            ],
        }
        for group in sorted(test_data, key=lambda g: g.id)
    ]
    mode = _MODE_TABLE.get((problem.grading_type, has_subtasks), "BATCH")
    new_manifest: dict[str, Any] = {
        "schema_version": 1,
        "mode": mode,
        "subtasks": subtasks_list,
        "test_groups": test_groups,
        "custom_scorer": custom_scorer,
        "communicator": communicator,
        "graders": _detect_graders(sorted(available_files)),
    }
    scorer_changed = bool(scorer_file) and scorer_file != current.custom_scorer_file
    comm_changed = bool(comm_file) and comm_file != current.communicator_file
    return new_manifest, scorer_changed, comm_changed


def auto_populate_grading_plan(
    *,
    entries: list[str],
    grading_type: str,
    scoring_style: str,
) -> AutoPopulatePlanDTO:
    manifest = build_judgels_manifest(
        sorted(entries),
        grading_type=grading_type,
        allow_incomplete_testcases=True,
        allow_empty_official=True,
        require_grading_files=False,
    )
    extracted = extract_grading_plan_from_manifest(manifest)

    if scoring_style == ScoringStyle.ICPC.value:
        sample_cases: list[GradingTestCasePlanDTO] = []
        official_cases: list[GradingTestCasePlanDTO] = []
        for group in extracted.test_data:
            if group.id == 0:
                sample_cases.extend(
                    GradingTestCasePlanDTO(input=tc.input, output=tc.output, subtask_ids=(0,))
                    for tc in group.test_cases
                )
            else:
                official_cases.extend(
                    GradingTestCasePlanDTO(input=tc.input, output=tc.output, subtask_ids=(-1,))
                    for tc in group.test_cases
                )
        groups: list[GradingTestGroupPlanDTO] = []
        if sample_cases:
            groups.append(GradingTestGroupPlanDTO(id=0, test_cases=tuple(sample_cases)))
        if official_cases:
            groups.append(GradingTestGroupPlanDTO(id=-1, test_cases=tuple(official_cases)))
        return AutoPopulatePlanDTO(test_data=tuple(groups), subtask_points=())

    # IOI (with subtasks): promote non-subtask group (-1) to subtask 1 if no explicit subtasks.
    subtask_groups = [g for g in extracted.test_data if g.id > 0]
    if subtask_groups:
        subtask_ids = tuple(g.id for g in subtask_groups)
        normalized_groups: list[GradingTestGroupPlanDTO] = []
        for group in extracted.test_data:
            if group.id == 0:
                normalized_groups.append(
                    GradingTestGroupPlanDTO(
                        id=0,
                        test_cases=tuple(
                            GradingTestCasePlanDTO(
                                input=tc.input,
                                output=tc.output,
                                subtask_ids=(0, *subtask_ids),
                            )
                            for tc in group.test_cases
                        ),
                    )
                )
            elif group.id > 0:
                normalized_groups.append(group)
        return AutoPopulatePlanDTO(
            test_data=tuple(normalized_groups),
            subtask_points=extracted.subtask_points,
        )

    promoted_groups: list[GradingTestGroupPlanDTO] = []
    has_official = False
    for group in extracted.test_data:
        if group.id == 0:
            promoted_groups.append(
                GradingTestGroupPlanDTO(
                    id=0,
                    test_cases=tuple(
                        GradingTestCasePlanDTO(
                            input=tc.input,
                            output=tc.output,
                            subtask_ids=(0, 1),
                        )
                        for tc in group.test_cases
                    ),
                )
            )
        elif group.id == -1 and group.test_cases:
            has_official = True
            promoted_groups.append(
                GradingTestGroupPlanDTO(
                    id=1,
                    test_cases=tuple(
                        GradingTestCasePlanDTO(
                            input=tc.input,
                            output=tc.output,
                            subtask_ids=(1,),
                        )
                        for tc in group.test_cases
                    ),
                )
            )
    return AutoPopulatePlanDTO(
        test_data=tuple(promoted_groups),
        subtask_points=(100.0,) if has_official else (),
    )
