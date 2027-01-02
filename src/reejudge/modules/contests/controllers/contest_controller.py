from __future__ import annotations

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.errors.exceptions import InvalidPayloadError
from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import CourseAccessPort
from reejudge.core.interfaces.contest_context_interface import ActiveExamSessionDTO
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.contests.controllers.base_contest_controller import (
    BaseCourseContestController,
)
from reejudge.modules.contests.controllers.responses import (
    ActiveExamSessionEnvelopeResponseSerializer,
    ActiveExamSessionResponseSerializer,
    ContestListResponseSerializer,
    ContestVirtualSessionResponseSerializer,
    LeaderboardResponseSerializer,
)
from reejudge.modules.contests.controllers.samples import LEADERBOARD_RESPONSE_EXAMPLE
from reejudge.modules.contests.services import ContestService


def _serialize_exam_session(
    session: ActiveExamSessionDTO,
    *,
    violation_recorded: bool = False,
) -> dict[str, object]:
    remaining = max(0, int(session.max_tab_switches) - int(session.tab_violation_count))
    return {
        "contest_id": session.contest_id,
        "contest_title": session.contest_title,
        "course_id": session.course_id,
        "user_id": session.user_id,
        "started_at": session.started_at,
        "ends_at": session.ends_at,
        "finished_at": session.finished_at,
        "allowed_problem_ids": sorted(session.allowed_problem_ids),
        "strict_tab_focus": session.strict_tab_focus,
        "max_tab_switches": session.max_tab_switches,
        "tab_switch_grace_seconds": session.tab_switch_grace_seconds,
        "tab_violation_count": session.tab_violation_count,
        "remaining_tab_switches": remaining,
        "last_violation_at": session.last_violation_at,
        "finish_reason": session.finish_reason,
        "auto_finished": session.finish_reason == "TAB_VIOLATION"
        and session.finished_at is not None,
        "violation_recorded": violation_recorded,
    }


class CourseContestsListController(BaseCourseContestController[ContestService]):
    service_class = ContestService
    access_port: CourseAccessPort | None = None

    @extend_schema(
        tags=["Contests"],
        summary="List contests registered for a course",
        description=(
            "Lists all contests configured for the specified course. For non-staff learners, "
            "problems of upcoming enforced exam contests are withheld until start_time."
        ),
        responses={
            200: ContestListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str) -> Response:
        is_staff = (self.access_port or get_course_access_adapter()).is_course_staff(
            request.user, course_id
        )
        contests = self._service.list_course_contests(course_id, is_staff=is_staff)
        return Response(
            ContestListResponseSerializer({"results": contests}).data,
            status=status.HTTP_200_OK,
        )


class ContestLeaderboardController(BaseCourseContestController[ContestService]):
    service_class = ContestService
    access_port: CourseAccessPort | None = None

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
        is_staff = (self.access_port or get_course_access_adapter()).is_course_staff(
            request.user, course_id
        )
        mode = str(request.query_params.get("mode", "OFFICIAL"))
        board = self._service.get_leaderboard(
            course_id=course_id,
            contest_id=contest_id,
            is_staff=is_staff,
            mode=mode,
            user_id=getattr(request.user, "id", None),
        )
        return Response(LeaderboardResponseSerializer(board).data, status=status.HTTP_200_OK)


class ContestVirtualStartController(BaseCourseContestController[ContestService]):
    service_class = ContestService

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


class ContestVirtualMeController(BaseCourseContestController[ContestService]):
    service_class = ContestService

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


class ActiveExamSessionController(ReejudgeAPIView):
    permission_classes = [IsAuthenticated]

    def __init__(self, service: ContestService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ContestService()

    @extend_schema(
        tags=["Contests"],
        summary="Get the authenticated user's currently active isolated exam session",
        description=(
            "Returns the caller's active per-user exam focus session (if any), "
            "or null when no isolated exam session is currently active."
        ),
        responses={
            200: ActiveExamSessionEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        session = self._service.get_my_active_exam_session(user_id=int(request.user.id))
        payload = {
            "active_session": _serialize_exam_session(session) if session is not None else None
        }
        return Response(
            ActiveExamSessionEnvelopeResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )


class ContestExamSessionFinishController(BaseCourseContestController[ContestService]):
    service_class = ContestService

    @extend_schema(
        tags=["Contests"],
        summary="Finish the current user's isolated exam session early",
        description=(
            "Marks the authenticated user's exam session as finished, releasing the 409 focus "
            "lock on other problems while closing further submissions to this exam."
        ),
        request=None,
        responses={
            200: ActiveExamSessionResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, course_id: str, contest_id: int) -> Response:
        session = self._service.finish_my_exam_session(
            course_id=course_id,
            contest_id=contest_id,
            user_id=int(request.user.id),
        )
        return Response(
            ActiveExamSessionResponseSerializer(_serialize_exam_session(session)).data,
            status=status.HTTP_200_OK,
        )


class ContestExamSessionTabViolationController(BaseCourseContestController[ContestService]):
    service_class = ContestService
    access_port: CourseAccessPort | None = None

    @extend_schema(
        tags=["Contests"],
        summary="Record a strict tab-focus violation for the current user's active exam session",
        description=(
            "Atomically increments the caller's server-side tab_violation_count (deduplicated "
            "within a 2-second window to prevent simultaneous blur/visibilitychange double "
            "counts). When tab_violation_count reaches max_tab_switches, the exam session is "
            "automatically finished with finish_reason=TAB_VIOLATION."
        ),
        request=None,
        responses={
            200: ActiveExamSessionResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, course_id: str, contest_id: int) -> Response:
        if (self.access_port or get_course_access_adapter()).is_course_staff(
            request.user, course_id
        ):
            raise InvalidPayloadError(
                "Staff accounts are exempt from strict tab-focus enforcement.",
                details={"contest_id": contest_id},
            )
        session, recorded = self._service.record_my_tab_violation(
            course_id=course_id,
            contest_id=contest_id,
            user_id=int(request.user.id),
        )
        return Response(
            ActiveExamSessionResponseSerializer(
                _serialize_exam_session(session, violation_recorded=recorded)
            ).data,
            status=status.HTTP_200_OK,
        )
