from __future__ import annotations

from typing import Any

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.core.interfaces.access_interface import (
    CourseAccessPort,
    OpenEdxOrDjangoAccessAdapter,
)
from reejudge.core.permissions import IsCourseStaff, IsEnrolledOrStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.contests.controllers.requests import (
    CreateContestRequestSerializer,
    UpdateContestRequestSerializer,
)
from reejudge.modules.contests.controllers.responses import (
    ContestListResponseSerializer,
    ContestResponseSerializer,
    ContestVirtualSessionResponseSerializer,
    LeaderboardResponseSerializer,
)
from reejudge.modules.contests.controllers.samples import (
    CREATE_CONTEST_REQUEST_EXAMPLE,
    LEADERBOARD_RESPONSE_EXAMPLE,
)
from reejudge.modules.contests.helpers.export_helper import (
    export_leaderboard_csv,
    export_leaderboard_json,
)
from reejudge.modules.contests.services import ContestService


class AdminCourseContestCreateController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))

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
        contest = self._service.create_contest(serializer.to_input_dto(course_id=course_id))
        return Response(ContestResponseSerializer(contest).data, status=status.HTTP_201_CREATED)


class AdminContestDetailController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def get_course_id(self, request: Request) -> str:
        del request
        contest_id = self.kwargs.get("contest_id")
        return self._service.resolve_course_id(contest_id) if isinstance(contest_id, int) else ""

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
        contest = self._service.update_contest(contest_id, serializer.to_input_dto())
        return Response(ContestResponseSerializer(contest).data, status=status.HTTP_200_OK)


class CourseContestsListController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))

    @extend_schema(
        tags=["Contests"],
        summary="List contests registered for a course",
        description="Lists all contests configured for the specified course.",
        responses={
            200: ContestListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str) -> Response:
        del request
        contests = self._service.list_course_contests(course_id)
        return Response(
            ContestListResponseSerializer({"results": contests}).data,
            status=status.HTTP_200_OK,
        )


class ContestLeaderboardController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]
    access_port: CourseAccessPort = OpenEdxOrDjangoAccessAdapter()

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))

    @extend_schema(
        tags=["Contests"],
        summary="Get ICPC or IOI contest leaderboard (automatic freeze_time and Redis cache)",
        description=(
            "Returns the ranked ICPC or IOI contest leaderboard, applying freeze_time "
            "for non-staff learners and caching results in Redis."
        ),
        parameters=[
            OpenApiParameter(
                name="mode",
                type=str,
                required=False,
                description="Scoreboard mode: OFFICIAL (default) or VIRTUAL.",
            ),
        ],
        responses={
            200: LeaderboardResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[LEADERBOARD_RESPONSE_EXAMPLE],
    )
    def get(self, request: Request, course_id: str, contest_id: int) -> Response:
        is_staff = self.access_port.is_course_staff(request.user, course_id)
        mode = str(request.query_params.get("mode", "OFFICIAL"))
        board = self._service.get_leaderboard(
            course_id=course_id,
            contest_id=contest_id,
            is_staff=is_staff,
            mode=mode,
            user_id=getattr(request.user, "id", None),
        )
        return Response(LeaderboardResponseSerializer(board).data, status=status.HTTP_200_OK)


class ContestVirtualStartController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))

    @extend_schema(
        tags=["Contests"],
        summary="Start or resume a personal virtual contest session",
        description="Starts a timed virtual contest session after the official contest has ended.",
        request=None,
        responses={
            201: ContestVirtualSessionResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, course_id: str, contest_id: int) -> Response:
        session = self._service.start_virtual_session(
            course_id=course_id,
            contest_id=contest_id,
            user_id=int(request.user.id),
        )
        return Response(
            ContestVirtualSessionResponseSerializer(session).data,
            status=status.HTTP_201_CREATED,
        )


class ContestVirtualMeController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))

    @extend_schema(
        tags=["Contests"],
        summary="Get current user's virtual contest session",
        description="Returns start and end timestamps for the user's active virtual contest.",
        responses={
            200: ContestVirtualSessionResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str, contest_id: int) -> Response:
        session = self._service.get_my_virtual_session(
            course_id=course_id,
            contest_id=contest_id,
            user_id=int(request.user.id),
        )
        return Response(
            ContestVirtualSessionResponseSerializer(session).data,
            status=status.HTTP_200_OK,
        )


class AdminContestUnfreezeController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def get_course_id(self, request: Request) -> str:
        del request
        contest_id = self.kwargs.get("contest_id")
        return self._service.resolve_course_id(contest_id) if isinstance(contest_id, int) else ""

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


class AdminContestLeaderboardExportController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    def perform_content_negotiation(self, request: Request, force: bool = False) -> tuple[Any, str]:
        del request, force
        renderers = self.get_renderers()
        return (renderers[0], renderers[0].media_type)

    def get_course_id(self, request: Request) -> str:
        del request
        contest_id = self.kwargs.get("contest_id")
        return self._service.resolve_course_id(contest_id) if isinstance(contest_id, int) else ""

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
        if fmt == "json":
            resp = HttpResponse(
                export_leaderboard_json(board),
                content_type="application/json; charset=utf-8",
            )
            resp["Content-Disposition"] = (
                f'attachment; filename="contest-{contest_id}-leaderboard.json"'
            )
            return resp
        if fmt == "csv":
            resp = HttpResponse(
                export_leaderboard_csv(board),
                content_type="text/csv; charset=utf-8",
            )
            resp["Content-Disposition"] = (
                f'attachment; filename="contest-{contest_id}-leaderboard.csv"'
            )
            return resp
        raise InvalidPayloadError(
            "Unsupported export format. Expected csv or json.",
            details={"format": fmt},
        )
