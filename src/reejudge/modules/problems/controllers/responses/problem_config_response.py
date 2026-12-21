from __future__ import annotations

from rest_framework import serializers

from reejudge.core.errors.error_response import (
    ErrorDetailResponseSerializer,
    ErrorEnvelopeResponseSerializer,
)

__all__ = [
    "ErrorDetailResponseSerializer",
    "ErrorEnvelopeResponseSerializer",
    "ProblemConfigResponseSerializer",
    "ProblemSummaryResponseSerializer",
]


class ProblemSummaryResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    usage_key = serializers.CharField()
    course_id = serializers.CharField()
    slug = serializers.CharField()
    has_active_bundle = serializers.BooleanField()
    mode = serializers.CharField()
    grading_type = serializers.CharField()
    scoring_style = serializers.CharField()
    allowed_languages = serializers.ListField(child=serializers.CharField())
    starter_code = serializers.DictField(child=serializers.CharField())
    allow_custom_run = serializers.BooleanField()
    max_score = serializers.FloatField()
    due_date = serializers.DateTimeField(allow_null=True)


class ProblemConfigResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    usage_key = serializers.CharField()
    course_id = serializers.CharField()
    slug = serializers.CharField()
    active_bundle_id = serializers.IntegerField(allow_null=True)
    mode = serializers.CharField()
    grading_type = serializers.CharField()
    scoring_style = serializers.CharField()
    grading_policy = serializers.CharField()
    checker_type = serializers.CharField()
    float_epsilon = serializers.FloatField(allow_null=True)
    time_limit_ms = serializers.IntegerField()
    memory_limit_kb = serializers.IntegerField()
    allowed_languages = serializers.ListField(child=serializers.CharField())
    starter_code = serializers.DictField(child=serializers.CharField())
    max_score = serializers.FloatField()
    completion_threshold = serializers.FloatField()
    max_attempts = serializers.IntegerField(allow_null=True)
    allow_custom_run = serializers.BooleanField()
    show_correctness = serializers.CharField()
    due_date = serializers.DateTimeField(allow_null=True)
    reject_late_submissions = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
