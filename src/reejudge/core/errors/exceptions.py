from __future__ import annotations


class ReejudgeError(Exception):
    code: str = "INTERNAL_ERROR"
    http_status: int = 500
    default_message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        http_status: int | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        self.details: dict[str, object] = details if details is not None else {}
        super().__init__(self.message)


class InvalidPayloadError(ReejudgeError):
    code = "INVALID_PAYLOAD"
    http_status = 400
    default_message = "Request payload is invalid."


class InvalidLanguageError(ReejudgeError):
    code = "INVALID_LANGUAGE"
    http_status = 400
    default_message = "Programming language is not allowed for this problem."


class PayloadTooLargeError(ReejudgeError):
    code = "PAYLOAD_TOO_LARGE"
    http_status = 400
    default_message = "Request payload exceeds the maximum allowed size."


class InvalidZipArchiveError(ReejudgeError):
    code = "INVALID_ZIP_ARCHIVE"
    http_status = 400
    default_message = "Uploaded ZIP archive failed validation."


class InvalidHmacSignatureError(ReejudgeError):
    code = "INVALID_HMAC_SIGNATURE"
    http_status = 401
    default_message = "Worker authentication or HMAC signature is invalid."


class PermissionDeniedError(ReejudgeError):
    code = "PERMISSION_DENIED"
    http_status = 403
    default_message = "You do not have permission to perform this action."


class ContestNotStartedError(ReejudgeError):
    code = "CONTEST_NOT_STARTED"
    http_status = 403
    default_message = "This exam contest has not started yet."


class ContestEndedError(ReejudgeError):
    code = "CONTEST_ENDED"
    http_status = 403
    default_message = "This exam contest has already ended."


class ScoreboardHiddenError(ReejudgeError):
    code = "SCOREBOARD_HIDDEN"
    http_status = 403
    default_message = "The scoreboard is currently hidden for participants."


class ExamBankLockedError(ReejudgeError):
    code = "EXAM_BANK_LOCKED"
    http_status = 403
    default_message = (
        "This problem shares a bank problem with an active exam and is temporarily locked."
    )


class ExamSubmissionLockedError(ReejudgeError):
    code = "EXAM_SUBMISSION_LOCKED"
    http_status = 403
    default_message = (
        "Previous submissions for this problem are temporarily locked while an exam is active."
    )


class MaxAttemptsExceededError(ReejudgeError):
    code = "MAX_ATTEMPTS_EXCEEDED"
    http_status = 403
    default_message = "Maximum number of official attempts has been reached."


class ResourceNotFoundError(ReejudgeError):
    code = "RESOURCE_NOT_FOUND"
    http_status = 404
    default_message = "Requested resource was not found."


class ConflictError(ReejudgeError):
    code = "CONFLICT"
    http_status = 409
    default_message = "Request conflicts with the current state of the resource."


class ExamSessionLockedError(ReejudgeError):
    code = "EXAM_SESSION_LOCKED"
    http_status = 409
    default_message = (
        "You have an active exam session; other problems and previous submissions "
        "are temporarily locked until your exam ends."
    )


class HostCapabilityUnavailableError(ReejudgeError):
    code = "HOST_CAPABILITY_UNAVAILABLE"
    http_status = 501
    default_message = (
        "This host environment does not support the requested integration capability."
    )


class NoActiveTestcaseBundleError(ReejudgeError):
    code = "NO_ACTIVE_TESTCASE_BUNDLE"
    http_status = 409
    default_message = "Problem does not have an active published test case bundle."


class MaxPendingJobsExceededError(ReejudgeError):
    code = "MAX_PENDING_JOBS_EXCEEDED"
    http_status = 429
    default_message = "Too many pending grading jobs."


class BrokerUnavailableError(ReejudgeError):
    code = "BROKER_UNAVAILABLE"
    http_status = 503
    default_message = "Grading queue broker is temporarily unavailable."
