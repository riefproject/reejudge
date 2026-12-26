from __future__ import annotations

from rest_framework import serializers


class SubmitCodeResponseSerializer(serializers.Serializer):
    submission_id = serializers.IntegerField()
    grading_run_id = serializers.IntegerField()
    job_id = serializers.CharField()
    status = serializers.CharField()
    is_late = serializers.BooleanField()
    submitted_at = serializers.DateTimeField()


class CustomRunResponseSerializer(serializers.Serializer):
    custom_run_id = serializers.IntegerField()
    job_id = serializers.CharField()
    status = serializers.CharField()
    created_at = serializers.DateTimeField()


class SampleTestcaseResponseSerializer(serializers.Serializer):
    case_index = serializers.IntegerField()
    input = serializers.CharField()
    output = serializers.CharField()


class SampleTestcaseListResponseSerializer(serializers.Serializer):
    results = SampleTestcaseResponseSerializer(many=True)


class SubmissionStatusResponseSerializer(serializers.Serializer):
    submission_id = serializers.IntegerField()
    grading_run_id = serializers.IntegerField()
    job_id = serializers.CharField()
    problem_id = serializers.IntegerField()
    course_id = serializers.CharField()
    user_id = serializers.IntegerField()
    language = serializers.CharField()
    status = serializers.CharField()
    verdict = serializers.CharField(allow_null=True)
    raw_score = serializers.FloatField(allow_null=True)
    max_time_ms = serializers.IntegerField(allow_null=True)
    max_memory_kb = serializers.IntegerField(allow_null=True)
    details_json = serializers.DictField(child=serializers.JSONField(), allow_null=True)
    is_late = serializers.BooleanField()
    is_masked = serializers.BooleanField()
    submitted_at = serializers.DateTimeField()
    graded_at = serializers.DateTimeField(allow_null=True)


class CustomRunStatusResponseSerializer(serializers.Serializer):
    custom_run_id = serializers.IntegerField()
    job_id = serializers.CharField()
    problem_id = serializers.IntegerField()
    user_id = serializers.IntegerField()
    language = serializers.CharField()
    status = serializers.CharField()
    verdict = serializers.CharField(allow_null=True)
    time_ms = serializers.IntegerField(allow_null=True)
    memory_kb = serializers.IntegerField(allow_null=True)
    compile_output = serializers.CharField()
    stdout_text = serializers.CharField()
    stderr_text = serializers.CharField()
    created_at = serializers.DateTimeField()


class SubmissionHistoryItemResponseSerializer(serializers.Serializer):
    submission_id = serializers.IntegerField()
    problem_id = serializers.IntegerField()
    course_id = serializers.CharField()
    user_id = serializers.IntegerField()
    language = serializers.CharField()
    status = serializers.CharField()
    verdict = serializers.CharField(allow_null=True)
    raw_score = serializers.FloatField(allow_null=True)
    max_time_ms = serializers.IntegerField(allow_null=True)
    max_memory_kb = serializers.IntegerField(allow_null=True)
    is_late = serializers.BooleanField()
    is_staff_submission = serializers.BooleanField()
    is_masked = serializers.BooleanField()
    submitted_at = serializers.DateTimeField()
    graded_at = serializers.DateTimeField(allow_null=True)
    source_code = serializers.CharField(allow_null=True)
    details_json = serializers.DictField(child=serializers.JSONField(), allow_null=True)
    problem_title = serializers.CharField(required=False, allow_blank=True, default="")
    problem_slug = serializers.CharField(required=False, allow_blank=True, default="")
    chapter = serializers.CharField(required=False, allow_blank=True, default="")
    subchapter = serializers.CharField(required=False, allow_blank=True, default="")
    username = serializers.CharField(required=False, allow_blank=True, default="")


class SubmissionHistoryListResponseSerializer(serializers.Serializer):
    page = serializers.IntegerField()
    size = serializers.IntegerField(required=False)
    page_size = serializers.IntegerField()
    total_count = serializers.IntegerField(required=False, allow_null=True)
    sort_by = serializers.CharField(required=False)
    dir = serializers.CharField(required=False)
    results = SubmissionHistoryItemResponseSerializer(many=True)


class RejudgeResponseSerializer(serializers.Serializer):
    submission_id = serializers.IntegerField()
    grading_run_id = serializers.IntegerField()
    run_no = serializers.IntegerField()
    job_id = serializers.CharField()
    status = serializers.CharField()


class BulkRejudgeResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    total_rejudged = serializers.IntegerField()
    grading_run_ids = serializers.ListField(child=serializers.IntegerField())


class LanguageInitialCodeResponseSerializer(serializers.Serializer):
    source_code = serializers.CharField(allow_blank=True)
    origin = serializers.CharField()
    submission_id = serializers.IntegerField(allow_null=True)
    submitted_at = serializers.DateTimeField(allow_null=True)


class EditorStateResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    allowed_languages = serializers.ListField(child=serializers.CharField())
    default_language = serializers.CharField()
    default_source_code = serializers.CharField(allow_blank=True)
    default_source_origin = serializers.CharField()
    last_submission_id = serializers.IntegerField(allow_null=True)
    last_submitted_at = serializers.DateTimeField(allow_null=True)
    initial_code_by_language = serializers.DictField(
        child=LanguageInitialCodeResponseSerializer(),
    )
    starter_code = serializers.DictField(child=serializers.CharField())
    bank_problem_id = serializers.IntegerField()
    time_limit_ms = serializers.IntegerField()
    memory_limit_kb = serializers.IntegerField()
    statement_format = serializers.CharField()
    statement_html = serializers.CharField(allow_blank=True)
    grading_type = serializers.CharField()
    has_active_bundle = serializers.BooleanField()
    allow_custom_run = serializers.BooleanField()
