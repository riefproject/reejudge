from __future__ import annotations

from django.db import transaction

from reejudge.modules.bundles.models.testcase_bundle_model import TestcaseBundle
from reejudge.modules.problems.dtos.bank_problem_dto import (
    GradingSpecDTO,
    UpdateGradingSpecDTO,
)
from reejudge.modules.problems.models.grading_spec_model import GradingSpec

_UPDATABLE_SPEC_FIELDS = frozenset(
    {
        "label",
        "grading_type",
        "scoring_style",
        "checker_type",
        "float_epsilon",
        "time_limit_ms",
        "memory_limit_kb",
        "allowed_languages",
        "starter_code",
    }
)


def grading_spec_to_dto(instance: GradingSpec) -> GradingSpecDTO:
    return GradingSpecDTO(
        id=instance.id,
        label=instance.label,
        active_bundle_id=instance.active_bundle_id,
        grading_type=instance.grading_type,
        scoring_style=instance.scoring_style,
        checker_type=instance.checker_type,
        float_epsilon=instance.float_epsilon,
        time_limit_ms=instance.time_limit_ms,
        memory_limit_kb=instance.memory_limit_kb,
        allowed_languages=tuple(instance.allowed_languages or ()),
        starter_code=dict(instance.starter_code or {}),
        created_at=instance.created_at,
        updated_at=instance.updated_at,
    )


class GradingSpecRepository:
    def get_by_id(self, spec_id: int) -> GradingSpecDTO | None:
        instance = GradingSpec.objects.filter(id=spec_id).first()
        return grading_spec_to_dto(instance) if instance is not None else None

    def update_spec(self, spec_id: int, dto: UpdateGradingSpecDTO) -> GradingSpecDTO | None:
        instance = GradingSpec.objects.filter(id=spec_id).first()
        if instance is None:
            return None
        changed_fields: list[str] = []
        for field_name, value in dto.provided_changes().items():
            if field_name not in _UPDATABLE_SPEC_FIELDS:
                continue
            if field_name == "allowed_languages" and isinstance(value, tuple):
                value = list(value)
            elif field_name == "starter_code" and isinstance(value, dict):
                value = dict(value)
            setattr(instance, field_name, value)
            changed_fields.append(field_name)
        if changed_fields:
            changed_fields.append("updated_at")
            instance.save(update_fields=changed_fields)
        return grading_spec_to_dto(instance)

    def set_active_bundle(self, spec_id: int, bundle_id: int | None) -> None:
        GradingSpec.objects.filter(id=spec_id).update(active_bundle_id=bundle_id)

    def clone_spec(
        self,
        source_spec_id: int,
        *,
        label: str = "",
        actor_user_id: int = 0,
    ) -> GradingSpecDTO | None:
        source = (
            GradingSpec.objects.select_related("active_bundle").filter(id=source_spec_id).first()
        )
        if source is None:
            return None

        with transaction.atomic():
            cloned = GradingSpec.objects.create(
                label=label or source.label,
                grading_type=source.grading_type,
                scoring_style=source.scoring_style,
                checker_type=source.checker_type,
                float_epsilon=source.float_epsilon,
                time_limit_ms=source.time_limit_ms,
                memory_limit_kb=source.memory_limit_kb,
                allowed_languages=list(source.allowed_languages or []),
                starter_code=dict(source.starter_code or {}),
            )
            source_bundle = source.active_bundle
            if source_bundle is not None:
                cloned_bundle = TestcaseBundle.objects.create(
                    grading_spec=cloned,
                    sha256=source_bundle.sha256,
                    storage_path=source_bundle.storage_path,
                    archive_size_bytes=source_bundle.archive_size_bytes,
                    file_count=source_bundle.file_count,
                    manifest_json=dict(source_bundle.manifest_json),
                    checker_language=source_bundle.checker_language,
                    verification_status=source_bundle.verification_status,
                    verification_log=source_bundle.verification_log,
                    uploaded_by_user_id=actor_user_id or source_bundle.uploaded_by_user_id,
                )
                cloned.active_bundle = cloned_bundle
                cloned.save(update_fields=["active_bundle", "updated_at"])
        return grading_spec_to_dto(cloned)
