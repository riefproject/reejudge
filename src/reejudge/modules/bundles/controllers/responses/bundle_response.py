from __future__ import annotations

from rest_framework import serializers


class BundleResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    problem_id = serializers.IntegerField()
    sha256 = serializers.CharField()
    archive_size_bytes = serializers.IntegerField()
    file_count = serializers.IntegerField()
    checker_language = serializers.CharField(allow_null=True)
    verification_status = serializers.CharField()
    is_active = serializers.BooleanField()
    manifest_json = serializers.DictField(child=serializers.JSONField())
    created_at = serializers.DateTimeField()
