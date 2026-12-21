from __future__ import annotations

from rest_framework import serializers


class CreateClarificationRequestSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    question = serializers.CharField(max_length=4000)


class AnswerClarificationRequestSerializer(serializers.Serializer):
    answer = serializers.CharField(max_length=4000)
    is_broadcast = serializers.BooleanField(default=False)


class CreateAnnouncementRequestSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    message = serializers.CharField(max_length=4000)
