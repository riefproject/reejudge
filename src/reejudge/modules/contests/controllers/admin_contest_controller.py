from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.modules.contests.controllers.base_contest_controller import BaseAdminContestController
from reejudge.modules.contests.controllers.requests import (
    CreateContestRequestSerializer,
    UpdateContestRequestSerializer,
)
from reejudge.modules.contests.controllers.responses import (
    AdminExamSessionListResponseSerializer,
    ContestResponseSerializer,
    CourseSubsectionListResponseSerializer,
    ExamSessionReleaseResponseSerializer,
    LeaderboardResponseSerializer,
)
from reejudge.modules.contests.controllers.samples import CREATE_CONTEST_REQUEST_EXAMPLE
from reejudge.modules.contests.dtos.contest_dto import LeaderboardDTO
from reejudge.modules.contests.helpers.export_helper import (
    export_leaderboard_csv,
    export_leaderboard_json,
)
from reejudge.modules.contests.services import ContestService

_EXPORT_FORMATS: dict[str, tuple[Callable[[LeaderboardDTO], str], str]] = {
    "csv": (export_leaderboard_csv, "text/csv; charset=utf-8"),
    "json": (export_leaderboard_json, "application/json; charset=utf-8"),
}


class AdminCourseContestCreateController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Admin Contests"],
        summary="Create a contest and attach course problems",
        description="Creates a contest with optional freeze_time and problem alias mappings.",
        request=CreateContestRequestSerializer,
        responses={
            201: ContestResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
        examples=[CREATE_CONTEST_REQUEST_EXAMPLE],
    )
    def post(self, request: Request, course_id: str) -> Response:
        serializer = CreateContestRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor_id = int(request.user.id) if getattr(request.user, "id", None) is not None else None
        contest = self._service.create_contest(
            serializer.to_input_dto(course_id=course_id, actor_user_id=actor_id)
        )
        return Response(ContestResponseSerializer(contest).data, status=status.HTTP_201_CREATED)


class AdminContestDetailController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Admin Contests"],
        summary="Retrieve contest configuration and problem mappings",
        description="Returns contest metadata, timing, freeze state, and attached problem aliases.",
        responses={
            200: ContestResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, contest_id: int) -> Response:
        del request
        contest = self._service.get_contest(contest_id)
        return Response(ContestResponseSerializer(contest).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin Contests"],
        summary="Update contest settings or problem aliases and invalidate scoreboard cache",
        description=(
            "Updates contest schedule, freeze_time, or problems and clears cached scoreboards."
        ),
        request=UpdateContestRequestSerializer,
        responses={
            200: ContestResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def patch(self, request: Request, contest_id: int) -> Response:
        serializer = UpdateContestRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor_id = int(request.user.id) if getattr(request.user, "id", None) is not None else None
        contest = self._service.update_contest(
            contest_id,
            serializer.to_input_dto(actor_user_id=actor_id),
        )
        return Response(ContestResponseSerializer(contest).data, status=status.HTTP_200_OK)


class AdminContestUnfreezeController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Admin Contests"],
        summary="Unfreeze a frozen contest scoreboard",
        description="Sets unfrozen_at on the contest and invalidates Redis scoreboard caches.",
        request=None,
        responses={
            200: ContestResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, contest_id: int) -> Response:
        del request
        contest = self._service.unfreeze_contest(contest_id)
        return Response(ContestResponseSerializer(contest).data, status=status.HTTP_200_OK)


class AdminContestLeaderboardExportController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    def perform_content_negotiation(self, request: Request, force: bool = False) -> tuple[Any, str]:
        del request, force
        renderers = self.get_renderers()
        return (renderers[0], renderers[0].media_type)

    @extend_schema(
        tags=["Admin Contests"],
        summary="Export official contest leaderboard as CSV or JSON",
        description="Exports the official ranked scoreboard with CSV formula-injection protection.",
        parameters=[
            OpenApiParameter(
                name="format",
                type=str,
                required=False,
                description="Export format: csv (default) or json.",
            ),
        ],
        responses={
            200: LeaderboardResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, contest_id: int) -> HttpResponse:
        contest = self._service.get_contest(contest_id)
        board = self._service.get_leaderboard(
            course_id=contest.course_id,
            contest_id=contest_id,
            is_staff=True,
        )
        fmt = str(request.query_params.get("format", "csv")).lower()
        handler = _EXPORT_FORMATS.get(fmt)
        if handler is None:
            raise InvalidPayloadError(
                "Unsupported export format. Expected csv or json.",
                details={"format": fmt},
            )
        formatter, content_type = handler
        resp = HttpResponse(formatter(board), content_type=content_type)
        resp["Content-Disposition"] = (
            f'attachment; filename="contest-{contest_id}-leaderboard.{fmt}"'
        )
        return resp


class AdminCourseSubsectionsController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Admin Contests"],
        summary="List course subsections containing Online Judge problems",
        description=(
            "Returns Open edX Subsections (sequentials) that contain at least one Reejudge "
            "problem block, together with exam detection signals, schedule dates, and any "
            "existing contest binding."
        ),
        responses={
            200: CourseSubsectionListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str) -> Response:
        del request
        items = self._service.list_course_subsections(course_id)
        return Response(
            CourseSubsectionListResponseSerializer({"results": items}).data,
            status=status.HTTP_200_OK,
        )


class AdminContestSyncSubsectionController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Admin Contests"],
        summary="Resync a bound contest from its Open edX subsection",
        description=(
            "Pulls the latest schedule (when both start and due are set) and Reejudge problem "
            "list from the bound Open edX Subsection into the contest."
        ),
        request=None,
        responses={
            200: ContestResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, contest_id: int) -> Response:
        del request
        contest = self._service.sync_bound_subsection(contest_id)
        return Response(ContestResponseSerializer(contest).data, status=status.HTTP_200_OK)


class AdminContestExamSessionsListController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Admin Contests"],
        summary="List participant exam sessions and tab-focus violations for a contest",
        description=(
            "Returns all recorded per-user exam sessions for this contest, including active "
            "status, tab_violation_count, last_violation_at, and finish_reason."
        ),
        responses={
            200: AdminExamSessionListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, contest_id: int) -> Response:
        del request
        sessions = self._service.list_contest_exam_sessions(contest_id)
        rows = [
            {
                "contest_id": item.contest_id,
                "contest_title": item.contest_title,
                "course_id": item.course_id,
                "user_id": item.user_id,
                "username": item.username,
                "participant_name": item.participant_name,
                "started_at": item.started_at,
                "ends_at": item.ends_at,
                "finished_at": item.finished_at,
                "strict_tab_focus": item.strict_tab_focus,
                "max_tab_switches": item.max_tab_switches,
                "tab_switch_grace_seconds": item.tab_switch_grace_seconds,
                "tab_violation_count": item.tab_violation_count,
                "remaining_tab_switches": max(
                    0, int(item.max_tab_switches) - int(item.tab_violation_count)
                ),
                "last_violation_at": item.last_violation_at,
                "finish_reason": item.finish_reason,
            }
            for item in sessions
        ]
        return Response(
            AdminExamSessionListResponseSerializer({"results": rows}).data,
            status=status.HTTP_200_OK,
        )


class AdminContestExamSessionReleaseController(BaseAdminContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Admin Contests"],
        summary="Release or reset a participant's isolated exam session",
        description=(
            "Deletes the specified user's exam session record for this contest so their "
            "per-user focus lock is lifted and they can re-enter if the exam window is still open."
        ),
        request=None,
        responses={
            200: ExamSessionReleaseResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, contest_id: int, user_id: int) -> Response:
        del request
        released = self._service.release_user_exam_session(
            contest_id=contest_id,
            user_id=user_id,
        )
        return Response(
            ExamSessionReleaseResponseSerializer({"released": released}).data,
            status=status.HTTP_200_OK,
        )
