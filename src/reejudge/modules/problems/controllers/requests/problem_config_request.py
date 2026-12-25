from __future__ import annotations

from typing import Any

from rest_framework import serializers

from reejudge.core.enums import (
    CheckerType,
    GradingPolicy,
    ProblemGradingType,
    ProblemMode,
    ScoringStyle,
    ShowCorrectness,
)
from reejudge.core.helpers.time_helper import to_utc
from reejudge.modules.problems.dtos.problem_config_dto import (
    GradingTestCasePlanDTO,
    GradingTestGroupPlanDTO,
    UpdateGradingPlanDTO,
    UpdateProblemConfigDTO,
)


class GradingTestCasePlanRequestSerializer(serializers.Serializer):
    input = serializers.CharField(allow_blank=False)
    output = serializers.CharField(required=False, allow_blank=True, default="")
    subtask_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        default=list,
    )


class GradingTestGroupPlanRequestSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    test_cases = GradingTestCasePlanRequestSerializer(many=True, default=list)


class AutoPopulateRequestSerializer(serializers.Serializer):
    grading_type = serializers.ChoiceField(
        choices=[item.value for item in ProblemGradingType],
        required=False,
    )
    scoring_style = serializers.ChoiceField(
        choices=[item.value for item in ScoringStyle],
        required=False,
    )


class UsageKeyQuerySerializer(serializers.Serializer):
    usage_key = serializers.CharField(
        required=True,
        allow_blank=False,
        help_text="Open edX XBlock usage key (block-v1:Org+Course+Run+type@reejudge+block@id).",
    )


class CourseHtmlBlocksQuerySerializer(serializers.Serializer):
    problem_id = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text=(
            "Optional numeric problem_id to restrict HTML block options to the same Open edX "
            "unit (vertical) as the problem."
        ),
    )


class AdminCourseProblemsQuerySerializer(serializers.Serializer):
    problem_id = serializers.IntegerField(required=False, min_value=1)
    exclude_problem_id = serializers.IntegerField(required=False, min_value=1)
    has_active_bundle = serializers.BooleanField(required=False, allow_null=True, default=None)
    title = serializers.CharField(required=False, allow_blank=True)
    course = serializers.CharField(required=False, allow_blank=True)
    chapter = serializers.CharField(required=False, allow_blank=True)
    slug = serializers.CharField(required=False, allow_blank=True)
    search = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text=(
            "Case-insensitive search across title, chapter, slug, course_id, usage_key, "
            "or numeric problem_id."
        ),
    )


class UpdateProblemConfigRequestSerializer(serializers.Serializer):
    slug = serializers.CharField(max_length=128, required=False, allow_blank=True)
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    chapter = serializers.CharField(max_length=255, required=False, allow_blank=True)
    statement_usage_key = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Optional Open edX HTML XBlock usage_key linked as this problem's statement.",
    )
    restore_statement_visibility = serializers.BooleanField(
        required=False,
        help_text=(
            "When unlinking or switching statement_usage_key, set visible_to_staff_only=False "
            "on the previously linked HTML block."
        ),
    )
    mode = serializers.ChoiceField(
        choices=[item.value for item in ProblemMode],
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
    grading_policy = serializers.ChoiceField(
        choices=[item.value for item in GradingPolicy],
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
        help_text="Non-empty subset of supported language codes: C, CPP20, PY312.",
    )
    starter_code = serializers.DictField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False),
        required=False,
        help_text="Optional per-language starter code map (keys: C, CPP20, PY312).",
    )
    max_score = serializers.FloatField(required=False)
    completion_threshold = serializers.FloatField(required=False)
    max_attempts = serializers.IntegerField(required=False, allow_null=True)
    allow_custom_run = serializers.BooleanField(required=False)
    show_correctness = serializers.ChoiceField(
        choices=[item.value for item in ShowCorrectness],
        required=False,
    )
    due_date = serializers.DateTimeField(required=False, allow_null=True)
    reject_late_submissions = serializers.BooleanField(required=False)
    test_data = GradingTestGroupPlanRequestSerializer(many=True, required=False)
    subtask_points = serializers.ListField(
        child=serializers.FloatField(),
        required=False,
    )
    custom_scorer_file = serializers.CharField(required=False, allow_blank=True)
    communicator_file = serializers.CharField(required=False, allow_blank=True)

    def to_dto(self) -> UpdateProblemConfigDTO:
        data: dict[str, Any] = dict(self.validated_data)
        kwargs: dict[str, Any] = {}
        plan_kwargs: dict[str, Any] = {}
        for key, value in data.items():
            if key == "allowed_languages":
                kwargs[key] = tuple(dict.fromkeys(value))
            elif key == "starter_code":
                kwargs[key] = dict(value)
            elif key == "due_date":
                kwargs[key] = to_utc(value) if value is not None else None
            elif key in ("slug", "title", "chapter"):
                kwargs[key] = value.strip()
            elif key == "statement_usage_key":
                kwargs[key] = value.strip() if isinstance(value, str) else value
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
                kwargs[key] = value
        if plan_kwargs:
            kwargs["grading_plan"] = UpdateGradingPlanDTO(**plan_kwargs)
        return UpdateProblemConfigDTO(**kwargs)
