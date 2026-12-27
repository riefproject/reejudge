from __future__ import annotations

from rest_framework import serializers

from reejudge.core.enums import ScoreboardVisibility, ScoringStyle
from reejudge.core.types import UNSET
from reejudge.modules.contests.dtos import (
    ContestProblemEntryInputDTO,
    CreateContestInputDTO,
    UpdateContestInputDTO,
)


class ContestProblemEntryRequestSerializer(serializers.Serializer):
    problem_id = serializers.IntegerField(min_value=1)
    alias = serializers.CharField(max_length=16)
    sort_order = serializers.IntegerField(default=0)


class CreateContestRequestSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    style = serializers.ChoiceField(
        choices=[ScoringStyle.ICPC.value, ScoringStyle.IOI.value],
        default=ScoringStyle.ICPC.value,
    )
    start_time = serializers.DateTimeField(required=False, allow_null=True, default=None)
    end_time = serializers.DateTimeField(required=False, allow_null=True, default=None)
    freeze_time = serializers.DateTimeField(required=False, allow_null=True, default=None)
    wrong_submission_penalty_minutes = serializers.IntegerField(min_value=0, default=20)
    allow_virtual = serializers.BooleanField(default=False)
    allowed_languages = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_null=True,
        default=list,
        help_text=(
            "Optional language code override for all problems in this contest. "
            "Empty list or null inherits per-problem allowed_languages."
        ),
    )
    bound_subsection_usage_key = serializers.CharField(
        max_length=255,
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        help_text=(
            "Optional Open edX Sequential (Subsection) usage key to bind this contest "
            "with 2-way schedule and problem synchronization."
        ),
    )
    enforce_exam_window = serializers.BooleanField(
        required=False,
        allow_null=True,
        default=None,
        help_text=(
            "When true, blocks non-staff access before start_time and submissions after end_time. "
            "Defaults to true when bound_subsection_usage_key is set, false otherwise."
        ),
    )
    isolate_exam_session = serializers.BooleanField(
        required=False,
        allow_null=True,
        default=None,
        help_text=(
            "When true (requires enforce_exam_window=true), activates a per-user focus lock "
            "(HTTP 409 EXAM_SESSION_LOCKED) on all other problems and prior submissions once "
            "the participant enters the exam, until the exam ends or they finish."
        ),
    )
    strict_tab_focus = serializers.BooleanField(
        required=False,
        default=False,
        help_text=(
            "When true (requires isolate_exam_session=true), enables browser tab-switch "
            "monitoring with server-side strike counting and automatic exam finish."
        ),
    )
    max_tab_switches = serializers.IntegerField(
        min_value=1,
        max_value=10,
        required=False,
        default=3,
        help_text="Allowed tab-switch violations before automatic exam finish (1-10).",
    )
    tab_switch_grace_seconds = serializers.IntegerField(
        min_value=3,
        max_value=30,
        required=False,
        default=5,
        help_text="Grace window in seconds before a tab blur counts as a violation (3-30).",
    )
    allow_custom_run_override = serializers.BooleanField(
        required=False,
        allow_null=True,
        default=None,
        help_text=(
            "Optional contest-level Custom Run override for BATCH, FUNCTIONAL, and INTERACTIVE "
            "problems (OUTPUT_ONLY always stays disabled). Defaults to true when "
            "strict_tab_focus=true and omitted; null inherits per-problem allow_custom_run."
        ),
    )
    scoreboard_visibility = serializers.ChoiceField(
        choices=[v.value for v in ScoreboardVisibility],
        required=False,
        default=ScoreboardVisibility.PUBLIC.value,
    )
    is_active = serializers.BooleanField(default=True)
    problems = ContestProblemEntryRequestSerializer(many=True, required=False, default=list)

    def to_input_dto(
        self,
        *,
        course_id: str,
        actor_user_id: int | None = None,
    ) -> CreateContestInputDTO:
        data = self.validated_data
        raw_langs = data.get("allowed_languages") or []
        allowed_languages = tuple(
            dict.fromkeys(str(lang).strip().upper() for lang in raw_langs if str(lang).strip())
        )
        raw_sub = data.get("bound_subsection_usage_key")
        bound_subsection = str(raw_sub).strip() if raw_sub else None
        problems = tuple(
            ContestProblemEntryInputDTO(
                problem_id=int(item["problem_id"]),
                alias=str(item["alias"]),
                sort_order=int(item.get("sort_order", 0)),
            )
            for item in data.get("problems", [])
        )
        return CreateContestInputDTO(
            course_id=course_id,
            title=str(data["title"]),
            style=str(data["style"]),
            start_time=data.get("start_time"),
            end_time=data.get("end_time"),
            freeze_time=data.get("freeze_time"),
            wrong_submission_penalty_minutes=int(data.get("wrong_submission_penalty_minutes", 20)),
            allow_virtual=bool(data.get("allow_virtual", False)),
            allowed_languages=allowed_languages,
            bound_subsection_usage_key=bound_subsection,
            enforce_exam_window=data.get("enforce_exam_window"),
            isolate_exam_session=data.get("isolate_exam_session"),
            strict_tab_focus=bool(data.get("strict_tab_focus", False)),
            max_tab_switches=int(data.get("max_tab_switches", 3)),
            tab_switch_grace_seconds=int(data.get("tab_switch_grace_seconds", 5)),
            allow_custom_run_override=data.get("allow_custom_run_override"),
            scoreboard_visibility=str(
                data.get("scoreboard_visibility", ScoreboardVisibility.PUBLIC.value)
            ),
            is_active=bool(data.get("is_active", True)),
            problems=problems,
            actor_user_id=actor_user_id,
        )


class UpdateContestRequestSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255, required=False)
    style = serializers.ChoiceField(
        choices=[ScoringStyle.ICPC.value, ScoringStyle.IOI.value],
        required=False,
    )
    start_time = serializers.DateTimeField(required=False)
    end_time = serializers.DateTimeField(required=False)
    freeze_time = serializers.DateTimeField(required=False, allow_null=True)
    wrong_submission_penalty_minutes = serializers.IntegerField(min_value=0, required=False)
    allow_virtual = serializers.BooleanField(required=False)
    allowed_languages = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_null=True,
        help_text=(
            "Optional language code override for all problems in this contest. "
            "Pass [] or null to clear override and inherit per-problem languages."
        ),
    )
    bound_subsection_usage_key = serializers.CharField(
        max_length=255,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    enforce_exam_window = serializers.BooleanField(required=False)
    isolate_exam_session = serializers.BooleanField(required=False)
    strict_tab_focus = serializers.BooleanField(required=False)
    max_tab_switches = serializers.IntegerField(min_value=1, max_value=10, required=False)
    tab_switch_grace_seconds = serializers.IntegerField(min_value=3, max_value=30, required=False)
    allow_custom_run_override = serializers.BooleanField(required=False, allow_null=True)
    scoreboard_visibility = serializers.ChoiceField(
        choices=[v.value for v in ScoreboardVisibility],
        required=False,
    )
    is_active = serializers.BooleanField(required=False)
    problems = ContestProblemEntryRequestSerializer(many=True, required=False)

    def to_input_dto(self, *, actor_user_id: int | None = None) -> UpdateContestInputDTO:
        data = self.validated_data
        allowed_langs_val: object = UNSET
        if "allowed_languages" in data:
            raw_langs = data["allowed_languages"] or []
            allowed_langs_val = tuple(
                dict.fromkeys(str(lang).strip().upper() for lang in raw_langs if str(lang).strip())
            )
        bound_sub_val: object = UNSET
        if "bound_subsection_usage_key" in data:
            raw_sub = data["bound_subsection_usage_key"]
            bound_sub_val = str(raw_sub).strip() if raw_sub else None
        problems_val: object = UNSET
        if "problems" in data:
            problems_val = tuple(
                ContestProblemEntryInputDTO(
                    problem_id=int(item["problem_id"]),
                    alias=str(item["alias"]),
                    sort_order=int(item.get("sort_order", 0)),
                )
                for item in data["problems"]
            )
        return UpdateContestInputDTO(
            title=data.get("title", UNSET),
            style=data.get("style", UNSET),
            start_time=data.get("start_time", UNSET),
            end_time=data.get("end_time", UNSET),
            freeze_time=data.get("freeze_time", UNSET),
            wrong_submission_penalty_minutes=data.get("wrong_submission_penalty_minutes", UNSET),
            allow_virtual=data.get("allow_virtual", UNSET),
            allowed_languages=allowed_langs_val,  # type: ignore[arg-type]
            bound_subsection_usage_key=bound_sub_val,  # type: ignore[arg-type]
            enforce_exam_window=data.get("enforce_exam_window", UNSET),
            isolate_exam_session=data.get("isolate_exam_session", UNSET),
            strict_tab_focus=data.get("strict_tab_focus", UNSET),
            max_tab_switches=data.get("max_tab_switches", UNSET),
            tab_switch_grace_seconds=data.get("tab_switch_grace_seconds", UNSET),
            allow_custom_run_override=data.get("allow_custom_run_override", UNSET),
            scoreboard_visibility=data.get("scoreboard_visibility", UNSET),
            is_active=data.get("is_active", UNSET),
            problems=problems_val,  # type: ignore[arg-type]
            actor_user_id=actor_user_id,
        )
