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
    verification_log = serializers.CharField(allow_null=True)
    is_active = serializers.BooleanField()
    manifest_json = serializers.DictField(child=serializers.JSONField())
    created_at = serializers.DateTimeField()


class CopyFromProblemResponseSerializer(serializers.Serializer):
    target_problem_id = serializers.IntegerField()
    source_problem_id = serializers.IntegerField()
    config_copied = serializers.BooleanField()
    copied_bundle = BundleResponseSerializer(allow_null=True)


class BundleFileEntryResponseSerializer(serializers.Serializer):
    path = serializers.CharField()
    size_bytes = serializers.IntegerField()
    category = serializers.CharField()


class BundleFileListResponseSerializer(serializers.Serializer):
    bundle_id = serializers.IntegerField()
    problem_id = serializers.IntegerField()
    sha256 = serializers.CharField()
    verification_status = serializers.CharField()
    is_active = serializers.BooleanField()
    files = BundleFileEntryResponseSerializer(many=True)


class BundleFileContentResponseSerializer(serializers.Serializer):
    path = serializers.CharField()
    size_bytes = serializers.IntegerField()
    preview_size_bytes = serializers.IntegerField()
    is_truncated = serializers.BooleanField()
    encoding = serializers.CharField()
    content = serializers.CharField(allow_blank=True)
