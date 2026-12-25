from __future__ import annotations

from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.modules.bundles.helpers.judgels_manifest_helper import repack_files_with_manifest
from reejudge.modules.bundles.helpers.manifest_plan_helper import (
    auto_populate_grading_plan,
    build_manifest_from_grading_plan,
    extract_grading_plan_from_manifest,
)
from reejudge.modules.bundles.services.bundle_service import BundleService
from reejudge.modules.problems.dtos.bank_problem_dto import GradingSpecDTO
from reejudge.modules.problems.dtos.problem_config_dto import (
    AutoPopulatePlanDTO,
    ProblemConfigDTO,
    ProblemGradingPlanDTO,
    UpdateGradingPlanDTO,
)


class BundleManifestPlanAdapter:
    """Adapter implementing ProblemBundleManifestPort backed by BundleService."""

    def __init__(self, bundle_service: BundleService | None = None) -> None:
        self._bundle_service = bundle_service if bundle_service is not None else BundleService()

    def get_grading_plan(self, problem: ProblemConfigDTO) -> ProblemGradingPlanDTO:
        manifest = self._bundle_service.get_active_or_latest_manifest(problem.id)
        return extract_grading_plan_from_manifest(manifest)

    def apply_grading_plan(
        self,
        problem: ProblemConfigDTO,
        plan: UpdateGradingPlanDTO,
        *,
        actor_user_id: int,
    ) -> tuple[int | None, ProblemGradingPlanDTO]:
        files, existing_manifest = self._bundle_service.load_active_or_latest_files(problem.id)
        if not files:
            raise InvalidPayloadError(
                "Upload at least one test case or helper file before saving grading plan.",
                details={"problem_id": problem.id},
            )
        new_manifest, scorer_changed, comm_changed = build_manifest_from_grading_plan(
            problem=problem,
            available_files=set(files.keys()),
            existing_manifest=existing_manifest,
            plan=plan,
        )
        bundle_bytes, sha256 = repack_files_with_manifest(files, new_manifest)
        bundle = self._bundle_service.persist_manifest_bundle(
            problem=problem,
            bundle_bytes=bundle_bytes,
            sha256=sha256,
            manifest=new_manifest,
            file_count=len(files) + 1,
            uploaded_by_user_id=actor_user_id,
            require_verification=scorer_changed or comm_changed,
        )
        updated_plan = extract_grading_plan_from_manifest(bundle.manifest_json)
        active_id = bundle.id if bundle.is_active else problem.active_bundle_id
        return active_id, updated_plan

    def auto_populate_plan(
        self,
        problem: ProblemConfigDTO,
        *,
        grading_type: str | None = None,
        scoring_style: str | None = None,
    ) -> AutoPopulatePlanDTO:
        files, _ = self._bundle_service.load_active_or_latest_files(problem.id)
        if not files:
            return AutoPopulatePlanDTO()
        return auto_populate_grading_plan(
            entries=list(files.keys()),
            grading_type=grading_type or problem.grading_type,
            scoring_style=scoring_style or problem.scoring_style,
        )

    def get_grading_plan_for_spec(self, grading_spec: GradingSpecDTO) -> ProblemGradingPlanDTO:
        manifest = self._bundle_service.get_active_or_latest_manifest_for_spec(
            grading_spec.id,
            grading_spec.active_bundle_id,
        )
        return extract_grading_plan_from_manifest(manifest)

    def apply_grading_plan_for_spec(
        self,
        grading_spec: GradingSpecDTO,
        plan: UpdateGradingPlanDTO,
        *,
        actor_user_id: int,
    ) -> tuple[int | None, ProblemGradingPlanDTO]:
        files, existing_manifest = self._bundle_service.load_active_or_latest_files_for_spec(
            grading_spec.id,
            grading_spec.active_bundle_id,
        )
        if not files:
            raise InvalidPayloadError(
                "Upload at least one test case or helper file before saving grading plan.",
                details={"grading_spec_id": grading_spec.id},
            )
        new_manifest, scorer_changed, comm_changed = build_manifest_from_grading_plan(
            problem=grading_spec,
            available_files=set(files.keys()),
            existing_manifest=existing_manifest,
            plan=plan,
        )
        bundle_bytes, sha256 = repack_files_with_manifest(files, new_manifest)
        bundle = self._bundle_service.persist_manifest_bundle_for_spec(
            spec=grading_spec,
            bundle_bytes=bundle_bytes,
            sha256=sha256,
            manifest=new_manifest,
            file_count=len(files) + 1,
            uploaded_by_user_id=actor_user_id,
            require_verification=scorer_changed or comm_changed,
        )
        updated_plan = extract_grading_plan_from_manifest(bundle.manifest_json)
        active_id = bundle.id if bundle.is_active else grading_spec.active_bundle_id
        return active_id, updated_plan

    def auto_populate_plan_for_spec(
        self,
        grading_spec: GradingSpecDTO,
        *,
        grading_type: str | None = None,
        scoring_style: str | None = None,
    ) -> AutoPopulatePlanDTO:
        files, _ = self._bundle_service.load_active_or_latest_files_for_spec(
            grading_spec.id,
            grading_spec.active_bundle_id,
        )
        if not files:
            return AutoPopulatePlanDTO()
        return auto_populate_grading_plan(
            entries=list(files.keys()),
            grading_type=grading_type or grading_spec.grading_type,
            scoring_style=scoring_style or grading_spec.scoring_style,
        )
