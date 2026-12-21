from __future__ import annotations

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from reejudge.core.errors.error_response import ErrorEnvelopeResponseSerializer
from reejudge.core.interfaces.access_interface import (
    CourseAccessPort,
    OpenEdxOrDjangoAccessAdapter,
)
from reejudge.core.permissions import IsEnrolledOrStaff, IsSubmissionOwnerOrStaff
from reejudge.core.views import ReejudgeAPIView
from reejudge.modules.submissions.controllers.requests import (
    CustomRunRequestSerializer,
    PaginationQuerySerializer,
    SubmitCodeRequestSerializer,
)
from reejudge.modules.submissions.controllers.responses import (
    CustomRunResponseSerializer,
    CustomRunStatusResponseSerializer,
    EditorStateResponseSerializer,
    SampleTestcaseListResponseSerializer,
    SubmissionHistoryListResponseSerializer,
    SubmissionStatusResponseSerializer,
    SubmitCodeResponseSerializer,
)
from reejudge.modules.submissions.controllers.samples import (
    CUSTOM_RUN_REQUEST_EXAMPLE,
    CUSTOM_RUN_RESPONSE_EXAMPLE,
    CUSTOM_RUN_STATUS_RESPONSE_EXAMPLE,
    EDITOR_STATE_RESPONSE_EXAMPLE,
    ERROR_MAX_PENDING_EXAMPLE,
    SUBMISSION_STATUS_RESPONSE_EXAMPLE,
    SUBMIT_CODE_REQUEST_EXAMPLE,
    SUBMIT_CODE_RESPONSE_EXAMPLE,
)
from reejudge.modules.submissions.dtos import CustomRunInputDTO, SubmitCodeInputDTO
from reejudge.modules.submissions.services import (
    CustomRunService,
    StatusPollingService,
    SubmissionQueryService,
    SubmissionService,
)


def _is_actor_staff(request: Request, course_id: str, access_port: CourseAccessPort) -> bool:
    return access_port.is_course_staff(request.user, course_id)


class ProblemSubmissionsController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]
    access_port: CourseAccessPort = OpenEdxOrDjangoAccessAdapter()

    def __init__(
        self,
        submit_service: SubmissionService | None = None,
        query_service: SubmissionQueryService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._submit_service = submit_service if submit_service is not None else SubmissionService()
        self._query_service = (
            query_service if query_service is not None else SubmissionQueryService()
        )

    def get_course_id(self, request: Request) -> str:
        problem_id = self.kwargs.get("problem_id")
        return (
            self._submit_service.resolve_course_id(problem_id)
            if isinstance(problem_id, int)
            else ""
        )

    @extend_schema(
        tags=["Submissions"],
        summary="Submit official solution code",
        description="Validates, reserves a pending slot, persists, and enqueues grading.",
        request=SubmitCodeRequestSerializer,
        responses={
            202: SubmitCodeResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            409: ErrorEnvelopeResponseSerializer,
            429: ErrorEnvelopeResponseSerializer,
        },
        examples=[
            SUBMIT_CODE_REQUEST_EXAMPLE,
            SUBMIT_CODE_RESPONSE_EXAMPLE,
            ERROR_MAX_PENDING_EXAMPLE,
        ],
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = SubmitCodeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        course_id = self._submit_service.resolve_course_id(problem_id)
        is_staff = _is_actor_staff(request, course_id, self.access_port)
        output = self._submit_service.submit_code(
            SubmitCodeInputDTO(
                problem_id=problem_id,
                course_id=course_id,
                user_id=int(request.user.id or 0),
                language=serializer.validated_data["language"],
                source_code=serializer.validated_data["source_code"],
                is_staff=is_staff,
            )
        )
        return Response(SubmitCodeResponseSerializer(output).data, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        tags=["Submissions"],
        summary="List current user's submission history for a problem",
        description=(
            "Returns paginated official submissions for the authenticated user on a problem, "
            "applying show_correctness masking rules."
        ),
        parameters=[PaginationQuerySerializer],
        responses={
            200: SubmissionHistoryListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, problem_id: int) -> Response:
        query = PaginationQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        page = query.validated_data["page"]
        page_size = query.validated_data["page_size"]

        course_id = self._submit_service.resolve_course_id(problem_id)
        is_staff = _is_actor_staff(request, course_id, self.access_port)
        items = self._query_service.list_problem_submissions_for_user(
            problem_id,
            user_id=int(request.user.id or 0),
            is_staff=is_staff,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
        payload = {"page": page, "page_size": page_size, "results": items}
        return Response(
            SubmissionHistoryListResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )


class ProblemCustomRunsController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(self, service: CustomRunService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else CustomRunService()

    def get_course_id(self, request: Request) -> str:
        problem_id = self.kwargs.get("problem_id")
        return self._service.resolve_course_id(problem_id) if isinstance(problem_id, int) else ""

    @extend_schema(
        tags=["Custom Runs"],
        summary="Run solution against custom stdin",
        description="Enqueues an ephemeral custom run with user-supplied stdin.",
        request=CustomRunRequestSerializer,
        responses={
            202: CustomRunResponseSerializer,
            400: ErrorEnvelopeResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
            429: ErrorEnvelopeResponseSerializer,
        },
        examples=[
            CUSTOM_RUN_REQUEST_EXAMPLE,
            CUSTOM_RUN_RESPONSE_EXAMPLE,
            ERROR_MAX_PENDING_EXAMPLE,
        ],
    )
    def post(self, request: Request, problem_id: int) -> Response:
        serializer = CustomRunRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        output = self._service.run_custom(
            CustomRunInputDTO(
                problem_id=problem_id,
                user_id=int(request.user.id or 0),
                language=serializer.validated_data["language"],
                source_code=serializer.validated_data["source_code"],
                custom_input=serializer.validated_data["custom_input"],
            )
        )
        return Response(CustomRunResponseSerializer(output).data, status=status.HTTP_202_ACCEPTED)


class ProblemSamplesController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(self, service: CustomRunService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else CustomRunService()

    def get_course_id(self, request: Request) -> str:
        problem_id = self.kwargs.get("problem_id")
        return self._service.resolve_course_id(problem_id) if isinstance(problem_id, int) else ""

    @extend_schema(
        tags=["Problems"],
        summary="Get public sample test cases (TestGroup 0 only)",
        description="Extracts and returns public sample input/output pairs from TestGroup 0.",
        responses={
            200: SampleTestcaseListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, problem_id: int) -> Response:
        samples = self._service.get_sample_testcases(problem_id)
        return Response(
            SampleTestcaseListResponseSerializer({"results": samples}).data,
            status=status.HTTP_200_OK,
        )


class SubmissionStatusController(ReejudgeAPIView):
    permission_classes = [IsSubmissionOwnerOrStaff]
    access_port: CourseAccessPort = OpenEdxOrDjangoAccessAdapter()

    def __init__(self, service: StatusPollingService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else StatusPollingService()

    def get_course_id(self, request: Request) -> str:
        del request
        submission_id = self.kwargs.get("submission_id")
        if isinstance(submission_id, int):
            return self._service.resolve_course_id_for_submission(submission_id)
        return ""

    @extend_schema(
        tags=["Submissions"],
        summary="Lightweight read-only status polling for an official submission",
        description=(
            "Polls current grading status, verdict, and execution metrics for a submission."
        ),
        responses={
            200: SubmissionStatusResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[SUBMISSION_STATUS_RESPONSE_EXAMPLE],
    )
    def get(self, request: Request, submission_id: int) -> Response:
        course_id = self.get_course_id(request)
        is_staff = _is_actor_staff(request, course_id, self.access_port)
        dto = self._service.get_submission_status(
            submission_id,
            actor_user_id=int(request.user.id or 0),
            is_staff=is_staff,
        )
        return Response(SubmissionStatusResponseSerializer(dto).data, status=status.HTTP_200_OK)


class CustomRunStatusController(ReejudgeAPIView):
    permission_classes = [IsSubmissionOwnerOrStaff]
    access_port: CourseAccessPort = OpenEdxOrDjangoAccessAdapter()

    def __init__(self, service: StatusPollingService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else StatusPollingService()

    def get_course_id(self, request: Request) -> str:
        del request
        custom_run_id = self.kwargs.get("custom_run_id")
        if isinstance(custom_run_id, int):
            return self._service.resolve_course_id_for_custom_run(custom_run_id)
        return ""

    @extend_schema(
        tags=["Custom Runs"],
        summary="Lightweight read-only status polling for a custom run",
        description="Polls grading status, stdout/stderr, and metrics for an ephemeral custom run.",
        responses={
            200: CustomRunStatusResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[CUSTOM_RUN_STATUS_RESPONSE_EXAMPLE],
    )
    def get(self, request: Request, custom_run_id: int) -> Response:
        course_id = self.get_course_id(request)
        is_staff = _is_actor_staff(request, course_id, self.access_port)
        dto = self._service.get_custom_run_status(
            custom_run_id,
            actor_user_id=int(request.user.id or 0),
            is_staff=is_staff,
        )
        return Response(CustomRunStatusResponseSerializer(dto).data, status=status.HTTP_200_OK)


class CustomRunDetailController(ReejudgeAPIView):
    permission_classes = [IsSubmissionOwnerOrStaff]
    access_port: CourseAccessPort = OpenEdxOrDjangoAccessAdapter()

    def __init__(self, service: StatusPollingService | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._service = service if service is not None else StatusPollingService()

    def get_course_id(self, request: Request) -> str:
        del request
        custom_run_id = self.kwargs.get("custom_run_id")
        if isinstance(custom_run_id, int):
            return self._service.resolve_course_id_for_custom_run(custom_run_id)
        return ""

    @extend_schema(
        tags=["Custom Runs"],
        summary="Delete a one-shot custom run",
        description="Deletes an ephemeral custom run record owned by the current user or staff.",
        responses={
            204: OpenApiResponse(description="Custom run deleted."),
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
    )
    def delete(self, request: Request, custom_run_id: int) -> Response:
        course_id = self.get_course_id(request)
        is_staff = _is_actor_staff(request, course_id, self.access_port)
        self._service.delete_custom_run(
            custom_run_id,
            actor_user_id=int(request.user.id or 0),
            is_staff=is_staff,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class CourseMySubmissionsController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]
    access_port: CourseAccessPort = OpenEdxOrDjangoAccessAdapter()

    def __init__(
        self,
        query_service: SubmissionQueryService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._query_service = (
            query_service if query_service is not None else SubmissionQueryService()
        )

    def get_course_id(self, request: Request) -> str:
        del request
        return str(self.kwargs.get("course_id", ""))

    @extend_schema(
        tags=["Submissions"],
        summary="List the authenticated user's submissions across all problems in a course",
        description="Returns paginated submission history for the current user across a course.",
        parameters=[PaginationQuerySerializer],
        responses={
            200: SubmissionHistoryListResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
        },
    )
    def get(self, request: Request, course_id: str) -> Response:
        query = PaginationQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        page = query.validated_data["page"]
        page_size = query.validated_data["page_size"]

        is_staff = _is_actor_staff(request, course_id, self.access_port)
        raw_problem_id = request.query_params.get("problem_id")
        problem_id = int(raw_problem_id) if raw_problem_id and raw_problem_id.isdigit() else None
        items = self._query_service.list_course_submissions_for_user(
            course_id,
            user_id=int(request.user.id or 0),
            is_staff=is_staff,
            problem_id=problem_id,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
        payload = {"page": page, "page_size": page_size, "results": items}
        return Response(
            SubmissionHistoryListResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )


class ProblemEditorStateController(ReejudgeAPIView):
    permission_classes = [IsEnrolledOrStaff]

    def __init__(
        self,
        query_service: SubmissionQueryService | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._query_service = (
            query_service if query_service is not None else SubmissionQueryService()
        )

    def get_course_id(self, request: Request) -> str:
        del request
        problem_id = self.kwargs.get("problem_id")
        if isinstance(problem_id, int):
            return self._query_service.resolve_course_id_for_problem(problem_id)
        return ""

    @extend_schema(
        tags=["Submissions"],
        summary="Get initial code editor state for current user",
        description=(
            "Returns the authenticated user's latest submitted source code per language "
            "(with starter code and empty-string fallbacks) without exposing verdicts or scores."
        ),
        responses={
            200: EditorStateResponseSerializer,
            401: ErrorEnvelopeResponseSerializer,
            403: ErrorEnvelopeResponseSerializer,
            404: ErrorEnvelopeResponseSerializer,
        },
        examples=[EDITOR_STATE_RESPONSE_EXAMPLE],
    )
    def get(self, request: Request, problem_id: int) -> Response:
        dto = self._query_service.get_editor_state(
            problem_id,
            user_id=int(request.user.id or 0),
        )
        return Response(EditorStateResponseSerializer(dto).data, status=status.HTTP_200_OK)
