from __future__ import annotations

from rest_framework import serializers

from reejudge.core.enums import GradingStatus, Verdict


class SubmitCodeRequestSerializer(serializers.Serializer):
    language = serializers.CharField(required=True, help_text="Language code: C, CPP20, or PY312.")
    source_code = serializers.CharField(
        required=True,
        allow_blank=True,
        trim_whitespace=False,
        help_text="UTF-8 source code (max 50 KB).",
    )


class CustomRunRequestSerializer(serializers.Serializer):
    language = serializers.CharField(required=True, help_text="Language code: C, CPP20, or PY312.")
    source_code = serializers.CharField(
        required=True,
        allow_blank=True,
        trim_whitespace=False,
        help_text="UTF-8 source code (max 50 KB).",
    )
    custom_input = serializers.CharField(
        required=False,
        default="",
        allow_blank=True,
        trim_whitespace=False,
        help_text="Optional custom stdin payload (max 64 KB).",
    )


class PaginationQuerySerializer(serializers.Serializer):
    page = serializers.IntegerField(required=False, default=1, min_value=1)
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=100)


class AdminSubmissionsQuerySerializer(PaginationQuerySerializer):
    problem_id = serializers.IntegerField(required=False, min_value=1)
    user_id = serializers.IntegerField(required=False, min_value=1)
    status = serializers.ChoiceField(
        choices=[item.value for item in GradingStatus],
        required=False,
    )
    verdict = serializers.ChoiceField(
        choices=[item.value for item in Verdict],
        required=False,
    )
    include_source = serializers.BooleanField(required=False, default=False)
