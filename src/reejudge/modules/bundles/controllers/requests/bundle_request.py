from __future__ import annotations

import json

from django.core.files.uploadedfile import UploadedFile
from rest_framework import serializers

from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.modules.bundles.dtos import (
    CopyFromProblemInputDTO,
    DeleteBundleFileInputDTO,
    UploadBundleFileInputDTO,
    UploadBundleInputDTO,
)


class UploadBundleRequestSerializer(serializers.Serializer):
    file = serializers.FileField(
        required=True,
        help_text="ZIP archive containing Judgels-formatted test cases.",
    )
    subtask_points = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text='Optional JSON object mapping subtask ID to points, e.g. {"1": 30, "2": 70}.',
    )

    def _parse_subtask_points(self) -> dict[int, float] | None:
        raw = self.validated_data.get("subtask_points", "")
        if not isinstance(raw, str) or not raw.strip():
            return None
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise InvalidPayloadError(
                "subtask_points must be valid JSON.",
                details={"field": "subtask_points"},
            ) from exc

        if not isinstance(decoded, dict):
            raise InvalidPayloadError(
                "subtask_points must be a JSON object mapping subtask IDs to numeric points.",
                details={"field": "subtask_points"},
            )

        parsed: dict[int, float] = {}
        for key, value in decoded.items():
            try:
                subtask_id = int(key)
                points = float(value)
            except (TypeError, ValueError) as exc:
                raise InvalidPayloadError(
                    "subtask_points keys must be integers and values must be numbers.",
                    details={"field": "subtask_points"},
                ) from exc
            parsed[subtask_id] = points
        return parsed

    def to_input_dto(
        self,
        *,
        problem_id: int,
        uploaded_by_user_id: int,
    ) -> UploadBundleInputDTO:
        uploaded: UploadedFile = self.validated_data["file"]
        archive_bytes = uploaded.read()
        return UploadBundleInputDTO(
            problem_id=problem_id,
            uploaded_by_user_id=uploaded_by_user_id,
            archive_bytes=archive_bytes,
            subtask_points=self._parse_subtask_points(),
        )


class UploadBundleFileRequestSerializer(serializers.Serializer):
    file = serializers.FileField(
        required=True,
        help_text="Single test case, helper, scorer, communicator, or grader file.",
    )
    path = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text=(
            "Optional target path, e.g. helpers/scorer.cpp. Defaults to the uploaded filename."
        ),
    )

    def to_input_dto(
        self,
        *,
        problem_id: int,
        bundle_id: int | None,
        uploaded_by_user_id: int,
    ) -> UploadBundleFileInputDTO:
        uploaded: UploadedFile = self.validated_data["file"]
        raw_path = str(self.validated_data.get("path") or "").strip()
        return UploadBundleFileInputDTO(
            problem_id=problem_id,
            bundle_id=bundle_id,
            uploaded_by_user_id=uploaded_by_user_id,
            path=raw_path or uploaded.name,
            file_bytes=uploaded.read(),
        )


class DeleteBundleFileQuerySerializer(serializers.Serializer):
    path = serializers.CharField(
        required=True,
        allow_blank=False,
        help_text="Path of the file to delete from the problem collection.",
    )

    def to_input_dto(
        self,
        *,
        problem_id: int,
        bundle_id: int,
        uploaded_by_user_id: int,
    ) -> DeleteBundleFileInputDTO:
        return DeleteBundleFileInputDTO(
            problem_id=problem_id,
            bundle_id=bundle_id,
            uploaded_by_user_id=uploaded_by_user_id,
            path=str(self.validated_data["path"]),
        )


class CopyFromProblemRequestSerializer(serializers.Serializer):
    source_problem_id = serializers.IntegerField(
        min_value=1,
        help_text="Numeric problem_id of the source problem to copy config and active bundle from.",
    )

    def to_input_dto(
        self,
        *,
        target_problem_id: int,
        actor_user_id: int,
    ) -> CopyFromProblemInputDTO:
        return CopyFromProblemInputDTO(
            target_problem_id=target_problem_id,
            source_problem_id=int(self.validated_data["source_problem_id"]),
            actor_user_id=actor_user_id,
        )


class BundleFilePathQuerySerializer(serializers.Serializer):
    path = serializers.CharField(
        required=True,
        allow_blank=False,
        help_text="Path of a file inside the immutable bundle ZIP archive.",
    )
