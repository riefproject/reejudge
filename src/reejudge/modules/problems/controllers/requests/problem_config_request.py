from __future__ import annotations

from typing import Any

from rest_framework import serializers

from reejudge.core.enums import (
    CheckerType,
    GradingPolicy,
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
        provided = frozenset(data.keys())

        raw_langs = data.get("allowed_languages")
        languages = tuple(dict.fromkeys(raw_langs)) if raw_langs is not None else None

        raw_due = data.get("due_date")
        due_date = to_utc(raw_due) if raw_due is not None else None

        raw_slug = data.get("slug")
        slug = raw_slug.strip() if isinstance(raw_slug, str) else None

        return UpdateProblemConfigDTO(
            slug=slug,
            mode=data.get("mode"),
            scoring_style=data.get("scoring_style"),
            grading_policy=data.get("grading_policy"),
            checker_type=data.get("checker_type"),
            float_epsilon=data.get("float_epsilon"),
            time_limit_ms=data.get("time_limit_ms"),
            memory_limit_kb=data.get("memory_limit_kb"),
            allowed_languages=languages,
            max_score=data.get("max_score"),
            completion_threshold=data.get("completion_threshold"),
            max_attempts=data.get("max_attempts"),
            allow_custom_run=data.get("allow_custom_run"),
            show_correctness=data.get("show_correctness"),
            due_date=due_date,
            reject_late_submissions=data.get("reject_late_submissions"),
            provided_fields=provided,
        )
