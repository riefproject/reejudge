from __future__ import annotations

from rest_framework import serializers

from reejudge.core.enums import GradingStatus, Verdict


class SubmitCodeRequestSerializer(serializers.Serializer):
    language = serializers.CharField(
        required=True,
        help_text="Language code: C, CPP20, PY312, JAVA21, NODE22, GO124, or RUST.",
    )
    source_code = serializers.CharField(
        required=True,
        allow_blank=True,
        trim_whitespace=False,
        help_text="UTF-8 source code (max 50 KB).",
    )


class OutputOnlySubmitRequestSerializer(serializers.Serializer):
    outputs = serializers.DictField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False),
        required=True,
        help_text="Map of test case output filenames (e.g. 'p_1.out') to output text.",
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


class AdminSubmissionsQuerySerializer(serializers.Serializer):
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
    title = serializers.CharField(required=False, allow_blank=True)
    course = serializers.CharField(required=False, allow_blank=True)
    chapter = serializers.CharField(required=False, allow_blank=True)
    subchapter = serializers.CharField(required=False, allow_blank=True)
    slug = serializers.CharField(required=False, allow_blank=True)
    username = serializers.CharField(required=False, allow_blank=True)
    search = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text=(
            "Case-insensitive search across username, problem_title, problem_slug, chapter, "
            "subchapter, course_id, language, status, verdict, or numeric IDs."
        ),
    )
    include_source = serializers.BooleanField(required=False, default=False)
