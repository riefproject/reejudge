from __future__ import annotations

from rest_framework import serializers


class ErrorDetailResponseSerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    details = serializers.DictField(child=serializers.JSONField())


class ErrorEnvelopeResponseSerializer(serializers.Serializer):
    error = ErrorDetailResponseSerializer()
