from __future__ import annotations

from rest_framework import serializers

from reejudge.core.errors.error_response import (
    ErrorDetailResponseSerializer,
    ErrorEnvelopeResponseSerializer,
)

__all__ = [
    "AutoPopulatePlanResponseSerializer",
    "ErrorDetailResponseSerializer",
    "ErrorEnvelopeResponseSerializer",
    "GradingTestCasePlanResponseSerializer",
    "GradingTestGroupPlanResponseSerializer",
    "ProblemConfigResponseSerializer",
    "ProblemDirectoryItemResponseSerializer",
    "ProblemDirectoryListResponseSerializer",
    "ProblemDirectorySyncResponseSerializer",
    "ProblemSummaryResponseSerializer",
]


class ProblemDirectoryItemResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    title = serializers.CharField()
    course_id = serializers.CharField()
    chapter = serializers.CharField(allow_blank=True)
    slug = serializers.CharField()
    usage_key = serializers.CharField()
    bank_problem_id = serializers.IntegerField()
    is_grading_overridden = serializers.BooleanField()
    shared_placement_count = serializers.IntegerField()
    is_setup_completed = serializers.BooleanField()
    has_active_bundle = serializers.BooleanField()
    active_bundle_id = serializers.IntegerField(allow_null=True)
    mode = serializers.CharField()
    grading_type = serializers.CharField()
    scoring_style = serializers.CharField()
    updated_at = serializers.DateTimeField()


class ProblemDirectoryListResponseSerializer(serializers.Serializer):
    page = serializers.IntegerField()
    size = serializers.IntegerField()
    page_size = serializers.IntegerField()
    total_count = serializers.IntegerField()
    sort_by = serializers.CharField()
    dir = serializers.CharField()
    results = ProblemDirectoryItemResponseSerializer(many=True)


class ProblemDirectorySyncResponseSerializer(serializers.Serializer):
    course_id = serializers.CharField()
    synced_count = serializers.IntegerField()
    created_count = serializers.IntegerField()
    updated_count = serializers.IntegerField()
    total_problems = serializers.IntegerField()


class GradingTestCasePlanResponseSerializer(serializers.Serializer):
    input = serializers.CharField()
    output = serializers.CharField(allow_blank=True)
    subtask_ids = serializers.ListField(child=serializers.IntegerField())


class GradingTestGroupPlanResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    test_cases = GradingTestCasePlanResponseSerializer(many=True)


class AutoPopulatePlanResponseSerializer(serializers.Serializer):
    test_data = GradingTestGroupPlanResponseSerializer(many=True)
    subtask_points = serializers.ListField(child=serializers.FloatField())


class ProblemSummaryResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    usage_key = serializers.CharField()
    course_id = serializers.CharField()
    slug = serializers.CharField()
    title = serializers.CharField(allow_blank=True)
    chapter = serializers.CharField(allow_blank=True)
    bank_problem_id = serializers.IntegerField()
    is_grading_overridden = serializers.BooleanField()
    is_setup_completed = serializers.BooleanField()
    has_active_bundle = serializers.BooleanField()
    mode = serializers.CharField()
    grading_type = serializers.CharField()
    scoring_style = serializers.CharField()
    time_limit_ms = serializers.IntegerField()
    memory_limit_kb = serializers.IntegerField()
    allowed_languages = serializers.ListField(child=serializers.CharField())
    starter_code = serializers.DictField(child=serializers.CharField())
    allow_custom_run = serializers.BooleanField()
    max_score = serializers.FloatField()
    due_date = serializers.DateTimeField(allow_null=True)
    statement_format = serializers.CharField()
    statement_html = serializers.CharField(allow_blank=True)


class ProblemConfigResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    usage_key = serializers.CharField()
    course_id = serializers.CharField()
    slug = serializers.CharField()
    title = serializers.CharField(allow_blank=True)
    chapter = serializers.CharField(allow_blank=True)
    bank_problem_id = serializers.IntegerField()
    default_grading_spec_id = serializers.IntegerField()
    effective_grading_spec_id = serializers.IntegerField()
    is_grading_overridden = serializers.BooleanField()
    shared_placement_count = serializers.IntegerField()
    statement_format = serializers.CharField()
    statement_source = serializers.CharField(allow_blank=True)
    statement_html = serializers.CharField(allow_blank=True)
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
    is_setup_completed = serializers.BooleanField()
    test_data = GradingTestGroupPlanResponseSerializer(many=True)
    subtask_points = serializers.ListField(child=serializers.FloatField())
    custom_scorer_file = serializers.CharField(allow_blank=True)
    communicator_file = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
