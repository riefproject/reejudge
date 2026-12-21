from __future__ import annotations

from rest_framework import serializers


class ContestClarificationResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    contest_id = serializers.IntegerField()
    problem_id = serializers.IntegerField(allow_null=True)
    author_user_id = serializers.IntegerField()
    question = serializers.CharField()
    answer = serializers.CharField()
    is_broadcast = serializers.BooleanField()
    answered_by_user_id = serializers.IntegerField(allow_null=True)
    answered_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField()


class ContestClarificationListResponseSerializer(serializers.Serializer):
    results = ContestClarificationResponseSerializer(many=True)
