from __future__ import annotations

from typing import Any

from rest_framework import serializers

from reejudge.core.enums import (
    BankProblemVisibility,
    CheckerType,
    ProblemGradingType,
    ScoringStyle,
    StatementFormat,
)
from reejudge.modules.problems.controllers.requests.problem_config_request import (
    GradingTestGroupPlanRequestSerializer,
)
from reejudge.modules.problems.dtos.bank_problem_dto import (
    CreateBankProblemDTO,
    UpdateBankProblemDTO,
    UpdateGradingSpecDTO,
)
from reejudge.modules.problems.dtos.problem_config_dto import (
    GradingTestCasePlanDTO,
    GradingTestGroupPlanDTO,
    UpdateGradingPlanDTO,
)


class AdminBankProblemsQuerySerializer(serializers.Serializer):
    search = serializers.CharField(required=False, allow_blank=True)
    visibility = serializers.ChoiceField(
        choices=[item.value for item in BankProblemVisibility],
        required=False,
    )
    grading_type = serializers.ChoiceField(
        choices=[item.value for item in ProblemGradingType],
        required=False,
    )
    owner_only = serializers.BooleanField(required=False, allow_null=True, default=None)
    has_active_bundle = serializers.BooleanField(required=False, allow_null=True, default=None)


class CreateBankProblemRequestSerializer(serializers.Serializer):
    slug = serializers.CharField(max_length=128)
    title = serializers.CharField(max_length=255)
    statement_format = serializers.ChoiceField(
        choices=[item.value for item in StatementFormat],
        required=False,
        default=StatementFormat.MARKDOWN.value,
    )
    statement_source = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        trim_whitespace=False,
    )
    visibility = serializers.ChoiceField(
        choices=[item.value for item in BankProblemVisibility],
        required=False,
        default=BankProblemVisibility.SHARED_STAFF.value,
    )
    grading_type = serializers.ChoiceField(
        choices=[item.value for item in ProblemGradingType],
        required=False,
        default=ProblemGradingType.BATCH.value,
    )
    scoring_style = serializers.ChoiceField(
        choices=[item.value for item in ScoringStyle],
        required=False,
        default=ScoringStyle.IOI.value,
    )
    checker_type = serializers.ChoiceField(
        choices=[item.value for item in CheckerType],
        required=False,
        default=CheckerType.DIFF.value,
    )
    float_epsilon = serializers.FloatField(required=False, allow_null=True, default=None)
    time_limit_ms = serializers.IntegerField(required=False, default=2000)
    memory_limit_kb = serializers.IntegerField(required=False, default=262144)
    allowed_languages = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        default=lambda: ["C", "CPP20", "PY312"],
    )
    starter_code = serializers.DictField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False),
        required=False,
        default=dict,
    )

    def to_dto(self, owner_user_id: int) -> CreateBankProblemDTO:
        data: dict[str, Any] = dict(self.validated_data)
        return CreateBankProblemDTO(
            slug=str(data["slug"]).strip(),
            title=str(data["title"]).strip(),
            owner_user_id=owner_user_id,
            statement_format=str(data["statement_format"]),
            statement_source=str(data["statement_source"]),
            visibility=str(data["visibility"]),
            grading_type=str(data["grading_type"]),
            scoring_style=str(data["scoring_style"]),
            checker_type=str(data["checker_type"]),
            float_epsilon=data["float_epsilon"],
            time_limit_ms=int(data["time_limit_ms"]),
            memory_limit_kb=int(data["memory_limit_kb"]),
            allowed_languages=tuple(dict.fromkeys(data["allowed_languages"])),
            starter_code=dict(data["starter_code"]),
        )


class UpdateBankProblemRequestSerializer(serializers.Serializer):
    slug = serializers.CharField(max_length=128, required=False, allow_blank=False)
    title = serializers.CharField(max_length=255, required=False, allow_blank=False)
    statement_format = serializers.ChoiceField(
        choices=[item.value for item in StatementFormat],
        required=False,
    )
    statement_source = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=False,
    )
    visibility = serializers.ChoiceField(
        choices=[item.value for item in BankProblemVisibility],
        required=False,
    )
    grading_type = serializers.ChoiceField(
        choices=[item.value for item in ProblemGradingType],
        required=False,
    )
    scoring_style = serializers.ChoiceField(
        choices=[item.value for item in ScoringStyle],
        required=False,
    )
    checker_type = serializers.ChoiceField(
        choices=[item.value for item in CheckerType],
        required=False,
    )
    float_epsilon = serializers.FloatField(required=False, allow_null=True)
    time_limit_ms = serializers.IntegerField(required=False)
    memory_limit_kb = serializers.IntegerField(required=False)
    allowed_languages = serializers.ListField(
        child=serializers.CharField(),
        required=False,
    )
    starter_code = serializers.DictField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False),
        required=False,
    )
    test_data = GradingTestGroupPlanRequestSerializer(many=True, required=False)
    subtask_points = serializers.ListField(
        child=serializers.FloatField(),
        required=False,
    )
    custom_scorer_file = serializers.CharField(required=False, allow_blank=True)
    communicator_file = serializers.CharField(required=False, allow_blank=True)

    def to_dto(self) -> UpdateBankProblemDTO:
        data: dict[str, Any] = dict(self.validated_data)
        bank_kwargs: dict[str, Any] = {}
        spec_kwargs: dict[str, Any] = {}
        plan_kwargs: dict[str, Any] = {}
        spec_keys = {
            "grading_type",
            "scoring_style",
            "checker_type",
            "float_epsilon",
            "time_limit_ms",
            "memory_limit_kb",
            "allowed_languages",
            "starter_code",
        }
        for key, value in data.items():
            if key in spec_keys:
                if key == "allowed_languages":
                    spec_kwargs[key] = tuple(dict.fromkeys(value))
                elif key == "starter_code":
                    spec_kwargs[key] = dict(value)
                else:
                    spec_kwargs[key] = value
            elif key == "test_data":
                plan_kwargs["test_data"] = tuple(
                    GradingTestGroupPlanDTO(
                        id=int(group["id"]),
                        test_cases=tuple(
                            GradingTestCasePlanDTO(
                                input=str(tc["input"]),
                                output=str(tc.get("output", "")),
                                subtask_ids=tuple(int(sid) for sid in tc.get("subtask_ids", [])),
                            )
                            for tc in group.get("test_cases", [])
                        ),
                    )
                    for group in value
                )
            elif key == "subtask_points":
                plan_kwargs["subtask_points"] = tuple(float(pts) for pts in value)
            elif key in ("custom_scorer_file", "communicator_file"):
                plan_kwargs[key] = str(value).strip()
            else:
                bank_kwargs[key] = value
        if spec_kwargs:
            bank_kwargs["default_grading_spec"] = UpdateGradingSpecDTO(**spec_kwargs)
        if plan_kwargs:
            bank_kwargs["grading_plan"] = UpdateGradingPlanDTO(**plan_kwargs)
        return UpdateBankProblemDTO(**bank_kwargs)


class PreviewStatementRequestSerializer(serializers.Serializer):
    statement_format = serializers.ChoiceField(
        choices=[item.value for item in StatementFormat],
        required=True,
    )
    statement_source = serializers.CharField(
        required=True,
        allow_blank=True,
        trim_whitespace=False,
    )


class UploadBankProblemAssetRequestSerializer(serializers.Serializer):
    file = serializers.FileField(required=True)


class AttachBankProblemRequestSerializer(serializers.Serializer):
    bank_problem_id = serializers.IntegerField(required=False, min_value=1)
    source_placement_id = serializers.IntegerField(required=False, min_value=1)
    reset_override = serializers.BooleanField(required=False, default=True)


class ForkBankProblemRequestSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    slug = serializers.CharField(max_length=128, required=False, allow_blank=True)


class CreateGradingOverrideRequestSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
