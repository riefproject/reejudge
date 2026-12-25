from __future__ import annotations

from rest_framework import serializers

from reejudge.modules.problems.controllers.responses.problem_config_response import (
    GradingTestGroupPlanResponseSerializer,
)


class GradingSpecResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    label = serializers.CharField(allow_blank=True)
    active_bundle_id = serializers.IntegerField(allow_null=True)
    grading_type = serializers.CharField()
    scoring_style = serializers.CharField()
    checker_type = serializers.CharField()
    float_epsilon = serializers.FloatField(allow_null=True)
    time_limit_ms = serializers.IntegerField()
    memory_limit_kb = serializers.IntegerField()
    allowed_languages = serializers.ListField(child=serializers.CharField())
    starter_code = serializers.DictField(child=serializers.CharField())
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class BankProblemPlacementSummaryResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    usage_key = serializers.CharField()
    course_id = serializers.CharField()
    chapter = serializers.CharField(allow_blank=True)
    title = serializers.CharField(allow_blank=True)
    is_grading_overridden = serializers.BooleanField()


class BankProblemAssetResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    bank_problem_id = serializers.IntegerField()
    filename = serializers.CharField()
    content_type = serializers.CharField()
    size_bytes = serializers.IntegerField()
    url = serializers.CharField()
    uploaded_by_user_id = serializers.IntegerField()
    created_at = serializers.DateTimeField()


class BankProblemAssetListResponseSerializer(serializers.Serializer):
    bank_problem_id = serializers.IntegerField()
    assets = BankProblemAssetResponseSerializer(many=True)


class BankProblemDetailResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slug = serializers.CharField()
    title = serializers.CharField()
    statement_format = serializers.CharField()
    statement_source = serializers.CharField(allow_blank=True)
    statement_html = serializers.CharField(allow_blank=True)
    default_grading_spec = GradingSpecResponseSerializer()
    forked_from_id = serializers.IntegerField(allow_null=True)
    owner_user_id = serializers.IntegerField()
    visibility = serializers.CharField()
    placement_count = serializers.IntegerField()
    placements = BankProblemPlacementSummaryResponseSerializer(many=True)
    assets = BankProblemAssetResponseSerializer(many=True)
    test_data = GradingTestGroupPlanResponseSerializer(many=True)
    subtask_points = serializers.ListField(child=serializers.FloatField())
    custom_scorer_file = serializers.CharField(allow_blank=True)
    communicator_file = serializers.CharField(allow_blank=True)
    can_edit = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class BankProblemListItemResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slug = serializers.CharField()
    title = serializers.CharField()
    statement_format = serializers.CharField()
    grading_type = serializers.CharField()
    scoring_style = serializers.CharField()
    time_limit_ms = serializers.IntegerField()
    memory_limit_kb = serializers.IntegerField()
    has_active_bundle = serializers.BooleanField()
    active_bundle_id = serializers.IntegerField(allow_null=True)
    owner_user_id = serializers.IntegerField()
    visibility = serializers.CharField()
    placement_count = serializers.IntegerField()
    forked_from_id = serializers.IntegerField(allow_null=True)
    can_edit = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class BankProblemListResponseSerializer(serializers.Serializer):
    page = serializers.IntegerField()
    size = serializers.IntegerField()
    page_size = serializers.IntegerField()
    total_count = serializers.IntegerField()
    sort_by = serializers.CharField()
    dir = serializers.CharField()
    results = BankProblemListItemResponseSerializer(many=True)


class PreviewStatementResponseSerializer(serializers.Serializer):
    statement_format = serializers.CharField()
    statement_source = serializers.CharField(allow_blank=True)
    statement_html = serializers.CharField(allow_blank=True)
