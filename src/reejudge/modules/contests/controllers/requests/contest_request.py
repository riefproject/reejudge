from __future__ import annotations

from rest_framework import serializers

from reejudge.core.enums import ScoringStyle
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
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()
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
    is_active = serializers.BooleanField(default=True)
    problems = ContestProblemEntryRequestSerializer(many=True, required=False, default=list)

    def to_input_dto(self, *, course_id: str) -> CreateContestInputDTO:
        data = self.validated_data
        raw_langs = data.get("allowed_languages") or []
        allowed_languages = tuple(
            dict.fromkeys(str(lang).strip().upper() for lang in raw_langs if str(lang).strip())
        )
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
            start_time=data["start_time"],
            end_time=data["end_time"],
            freeze_time=data.get("freeze_time"),
            wrong_submission_penalty_minutes=int(data.get("wrong_submission_penalty_minutes", 20)),
            allow_virtual=bool(data.get("allow_virtual", False)),
            allowed_languages=allowed_languages,
            is_active=bool(data.get("is_active", True)),
            problems=problems,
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
    is_active = serializers.BooleanField(required=False)
    problems = ContestProblemEntryRequestSerializer(many=True, required=False)

    def to_input_dto(self) -> UpdateContestInputDTO:
        data = self.validated_data
        allowed_langs_val: object = UNSET
        if "allowed_languages" in data:
            raw_langs = data["allowed_languages"] or []
            allowed_langs_val = tuple(
                dict.fromkeys(str(lang).strip().upper() for lang in raw_langs if str(lang).strip())
            )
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
            is_active=data.get("is_active", UNSET),
            problems=problems_val,  # type: ignore[arg-type]
        )
