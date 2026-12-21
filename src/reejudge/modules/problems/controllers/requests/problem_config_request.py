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
from reejudge.modules.problems.dtos.problem_config_dto import UpdateProblemConfigDTO


class UsageKeyQuerySerializer(serializers.Serializer):
    usage_key = serializers.CharField(
        required=True,
        allow_blank=False,
        help_text="Open edX XBlock usage key (block-v1:Org+Course+Run+type@reejudge+block@id).",
    )


class UpdateProblemConfigRequestSerializer(serializers.Serializer):
    slug = serializers.CharField(max_length=128, required=False, allow_blank=True)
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

    def to_dto(self) -> UpdateProblemConfigDTO:
        data: dict[str, Any] = dict(self.validated_data)
        kwargs: dict[str, Any] = {}
        for key, value in data.items():
            if key == "allowed_languages":
                kwargs[key] = tuple(dict.fromkeys(value))
            elif key == "starter_code":
                kwargs[key] = dict(value)
            elif key == "due_date":
                kwargs[key] = to_utc(value) if value is not None else None
            elif key == "slug":
                kwargs[key] = value.strip()
            else:
                kwargs[key] = value
        return UpdateProblemConfigDTO(**kwargs)
