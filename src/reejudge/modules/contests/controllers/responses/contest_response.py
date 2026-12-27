from __future__ import annotations

from rest_framework import serializers


class ContestProblemItemResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    alias = serializers.CharField()
    sort_order = serializers.IntegerField()
    max_score = serializers.FloatField()
    problem_title = serializers.CharField(required=False, allow_blank=True, default="")
    chapter = serializers.CharField(required=False, allow_blank=True, default="")
    subchapter = serializers.CharField(required=False, allow_blank=True, default="")
    grading_type = serializers.CharField(required=False, default="BATCH")
    allow_custom_run = serializers.BooleanField(required=False, default=True)


class ContestResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    course_id = serializers.CharField()
    title = serializers.CharField()
    style = serializers.CharField()
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()
    freeze_time = serializers.DateTimeField(allow_null=True)
    unfrozen_at = serializers.DateTimeField(allow_null=True)
    wrong_submission_penalty_minutes = serializers.IntegerField()
    allow_virtual = serializers.BooleanField()
    allowed_languages = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        default=list,
    )
    bound_subsection_usage_key = serializers.CharField(allow_null=True, required=False)
    enforce_exam_window = serializers.BooleanField(default=False)
    isolate_exam_session = serializers.BooleanField(default=False)
    strict_tab_focus = serializers.BooleanField(default=False)
    max_tab_switches = serializers.IntegerField(default=3)
    tab_switch_grace_seconds = serializers.IntegerField(default=5)
    allow_custom_run_override = serializers.BooleanField(
        allow_null=True,
        required=False,
        default=None,
    )
    scoreboard_visibility = serializers.CharField(default="PUBLIC")
    is_active = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    problems = ContestProblemItemResponseSerializer(many=True)


class ContestListResponseSerializer(serializers.Serializer):
    results = ContestResponseSerializer(many=True)


class LeaderboardProblemCellResponseSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField()
    alias = serializers.CharField()
    verdict = serializers.CharField(allow_null=True)
    score = serializers.FloatField()
    is_accepted = serializers.BooleanField()
    wrong_attempts_before_ac = serializers.IntegerField()
    accepted_penalty_minutes = serializers.IntegerField(allow_null=True)
    is_first_to_solve = serializers.BooleanField(default=False)
    pending_attempts = serializers.IntegerField(default=0)


class LeaderboardRowResponseSerializer(serializers.Serializer):
    rank = serializers.IntegerField()
    user_id = serializers.IntegerField()
    username = serializers.CharField(required=False, allow_blank=True, default="")
    participant_name = serializers.CharField(required=False, allow_blank=True, default="")
    total_accepted = serializers.IntegerField()
    total_penalty = serializers.IntegerField()
    total_score = serializers.FloatField()
    is_virtual = serializers.BooleanField(default=False)
    last_accepted_at = serializers.DateTimeField(allow_null=True)
    last_affecting_at = serializers.DateTimeField(allow_null=True)
    problem_cells = LeaderboardProblemCellResponseSerializer(many=True)


class LeaderboardResponseSerializer(serializers.Serializer):
    contest_id = serializers.IntegerField()
    course_id = serializers.CharField()
    title = serializers.CharField()
    style = serializers.CharField()
    view = serializers.CharField()
    is_frozen = serializers.BooleanField()
    generated_at = serializers.DateTimeField()
    problems = ContestProblemItemResponseSerializer(many=True)
    rows = LeaderboardRowResponseSerializer(many=True)


class ContestVirtualSessionResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    contest_id = serializers.IntegerField()
    user_id = serializers.IntegerField()
    started_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    created_at = serializers.DateTimeField()


class CourseSubsectionSummaryResponseSerializer(serializers.Serializer):
    usage_key = serializers.CharField()
    course_id = serializers.CharField()
    chapter_title = serializers.CharField(allow_blank=True)
    display_name = serializers.CharField(allow_blank=True)
    format = serializers.CharField(allow_blank=True)
    graded = serializers.BooleanField()
    start = serializers.DateTimeField(allow_null=True)
    due = serializers.DateTimeField(allow_null=True)
    is_time_limited = serializers.BooleanField()
    default_time_limit_minutes = serializers.IntegerField(allow_null=True)
    is_proctored_exam = serializers.BooleanField()
    is_practice_exam = serializers.BooleanField()
    hide_after_due = serializers.BooleanField()
    is_exam_like = serializers.BooleanField()
    exam_signals = serializers.ListField(child=serializers.CharField())
    problem_ids = serializers.ListField(child=serializers.IntegerField())
    bound_contest_id = serializers.IntegerField(allow_null=True)
    bound_contest_title = serializers.CharField(allow_null=True)


class CourseSubsectionListResponseSerializer(serializers.Serializer):
    results = CourseSubsectionSummaryResponseSerializer(many=True)


class ActiveExamSessionResponseSerializer(serializers.Serializer):
    contest_id = serializers.IntegerField()
    contest_title = serializers.CharField()
    course_id = serializers.CharField()
    user_id = serializers.IntegerField()
    started_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField(allow_null=True)
    allowed_problem_ids = serializers.ListField(child=serializers.IntegerField())
    strict_tab_focus = serializers.BooleanField(default=False)
    max_tab_switches = serializers.IntegerField(default=3)
    tab_switch_grace_seconds = serializers.IntegerField(default=5)
    tab_violation_count = serializers.IntegerField(default=0)
    remaining_tab_switches = serializers.IntegerField(default=3)
    last_violation_at = serializers.DateTimeField(allow_null=True, default=None)
    finish_reason = serializers.CharField(allow_blank=True, default="")
    auto_finished = serializers.BooleanField(default=False)
    violation_recorded = serializers.BooleanField(required=False, default=False)


class ActiveExamSessionEnvelopeResponseSerializer(serializers.Serializer):
    active_session = ActiveExamSessionResponseSerializer(allow_null=True)


class ExamSessionReleaseResponseSerializer(serializers.Serializer):
    released = serializers.BooleanField()


class AdminExamSessionItemResponseSerializer(serializers.Serializer):
    contest_id = serializers.IntegerField()
    contest_title = serializers.CharField()
    course_id = serializers.CharField()
    user_id = serializers.IntegerField()
    username = serializers.CharField(allow_blank=True, default="")
    participant_name = serializers.CharField(allow_blank=True, default="")
    started_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField(allow_null=True)
    strict_tab_focus = serializers.BooleanField(default=False)
    max_tab_switches = serializers.IntegerField(default=3)
    tab_switch_grace_seconds = serializers.IntegerField(default=5)
    tab_violation_count = serializers.IntegerField(default=0)
    remaining_tab_switches = serializers.IntegerField(default=3)
    last_violation_at = serializers.DateTimeField(allow_null=True, default=None)
    finish_reason = serializers.CharField(allow_blank=True, default="")


class AdminExamSessionListResponseSerializer(serializers.Serializer):
    results = AdminExamSessionItemResponseSerializer(many=True)
