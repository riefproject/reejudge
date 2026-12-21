from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.permissions import IsCourseStaff, IsEnrolledOrStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.contests.controllers.requests import (
    AnswerClarificationRequestSerializer,
    CreateAnnouncementRequestSerializer,
    CreateClarificationRequestSerializer,
)
from reejudge.modules.contests.controllers.responses import (
    ContestClarificationListResponseSerializer,
    ContestClarificationResponseSerializer,
)
from reejudge.modules.contests.dtos.contest_v2_dto import (
    AnswerClarificationInputDTO,
    CreateClarificationInputDTO,
)
from reejudge.modules.contests.services import ClarificationService


class ContestClarificationsController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(self, service: ClarificationService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ClarificationService()

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))

    @extend_schema(
        tags=["Contests"],
        summary="List contest clarifications visible to current learner",
        description="Returns broadcast announcements and the current user's own questions.",
        responses={
            200: ContestClarificationListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str, contest_id: int) -> Response:
        items = self._service.list_for_learner(
            course_id=course_id,
            contest_id=contest_id,
            user_id=int(request.user.id),
        )
        return Response(
            ContestClarificationListResponseSerializer({"results": items}).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Contests"],
        summary="Submit a clarification question to contest staff",
        description="Creates a private clarification question for a contest or specific problem.",
        request=CreateClarificationRequestSerializer,
        responses={
            201: ContestClarificationResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, course_id: str, contest_id: int) -> Response:
        serializer = CreateClarificationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        item = self._service.ask_question(
            course_id=course_id,
            dto=CreateClarificationInputDTO(
                contest_id=contest_id,
                author_user_id=int(request.user.id),
                question=str(data["question"]),
                problem_id=data.get("problem_id"),
            ),
        )
        return Response(
            ContestClarificationResponseSerializer(item).data,
            status=status.HTTP_201_CREATED,
        )


class AdminContestClarificationsController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: ClarificationService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ClarificationService()

    def get_course_id(self, request: Request) -> str:
        del request
        contest_id = self.kwargs.get("contest_id")
        return self._service.resolve_course_id(contest_id) if isinstance(contest_id, int) else ""

    @extend_schema(
        tags=["Admin Contests"],
        summary="List all contest clarifications and announcements",
        description="Returns all private questions and broadcast announcements for contest staff.",
        responses={
            200: ContestClarificationListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, contest_id: int) -> Response:
        del request
        items = self._service.list_for_staff(contest_id=contest_id)
        return Response(
            ContestClarificationListResponseSerializer({"results": items}).data,
            status=status.HTTP_200_OK,
        )


class AdminContestClarificationAnswerController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: ClarificationService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ClarificationService()

    def get_course_id(self, request: Request) -> str:
        del request
        contest_id = self.kwargs.get("contest_id")
        return self._service.resolve_course_id(contest_id) if isinstance(contest_id, int) else ""

    @extend_schema(
        tags=["Admin Contests"],
        summary="Answer a contest clarification (private or broadcast)",
        description=(
            "Records staff answer and optionally broadcasts it to all contest participants."
        ),
        request=AnswerClarificationRequestSerializer,
        responses={
            200: ContestClarificationResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, contest_id: int, clarification_id: int) -> Response:
        serializer = AnswerClarificationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        item = self._service.answer_clarification(
            AnswerClarificationInputDTO(
                clarification_id=clarification_id,
                contest_id=contest_id,
                answered_by_user_id=int(request.user.id),
                answer=str(data["answer"]),
                is_broadcast=bool(data.get("is_broadcast", False)),
            )
        )
        return Response(
            ContestClarificationResponseSerializer(item).data,
            status=status.HTTP_200_OK,
        )


class AdminContestAnnouncementController(ReejudgeAPIView):
    permission_classes = [IsCourseStaff]

    def __init__(self, service: ClarificationService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else ClarificationService()

    def get_course_id(self, request: Request) -> str:
        del request
        contest_id = self.kwargs.get("contest_id")
        return self._service.resolve_course_id(contest_id) if isinstance(contest_id, int) else ""

    @extend_schema(
        tags=["Admin Contests"],
        summary="Broadcast a contest announcement to all participants",
        description=(
            "Creates an immediate broadcast clarification visible to all enrolled learners."
        ),
        request=CreateAnnouncementRequestSerializer,
        responses={
            201: ContestClarificationResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def post(self, request: Request, contest_id: int) -> Response:
        serializer = CreateAnnouncementRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        item = self._service.broadcast_announcement(
            contest_id=contest_id,
            actor_user_id=int(request.user.id),
            message=str(data["message"]),
            problem_id=data.get("problem_id"),
        )
        return Response(
            ContestClarificationResponseSerializer(item).data,
            status=status.HTTP_201_CREATED,
        )
