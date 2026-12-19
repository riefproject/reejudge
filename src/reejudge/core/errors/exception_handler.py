from __future__ import annotations

from rest_framework import exceptions as drf_exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_default_exception_handler

from reejudge.core.errors.exceptions import ReejudgeError

_STATUS_CODE_MAP: dict[int, str] = {
    400: "INVALID_PAYLOAD",
    401: "AUTHENTICATION_REQUIRED",
    403: "PERMISSION_DENIED",
    404: "RESOURCE_NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    429: "TOO_MANY_REQUESTS",
}


def build_error_payload(
    *,
    code: str,
    message: str,
    details: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details if details is not None else {},
        }
    }


def _extract_drf_message_and_details(
    exc: Exception,
    response: Response,
) -> tuple[str, dict[str, object]]:
    if isinstance(exc, drf_exceptions.ValidationError):
        raw = response.data
        details = raw if isinstance(raw, dict) else {"errors": raw}
        return "Request validation failed.", details

    if isinstance(response.data, dict) and "detail" in response.data:
        return str(response.data["detail"]), {}

    return str(exc) or "Request failed.", {}


def reejudge_exception_handler(
    exc: Exception,
    context: dict[str, object],
) -> Response | None:
    if isinstance(exc, ReejudgeError):
        return Response(
            build_error_payload(code=exc.code, message=exc.message, details=exc.details),
            status=exc.http_status,
        )

    response = drf_default_exception_handler(exc, context)
    if response is None:
        return None

    code = _STATUS_CODE_MAP.get(response.status_code, "API_ERROR")
    message, details = _extract_drf_message_and_details(exc, response)
    response.data = build_error_payload(code=code, message=message, details=details)
    return response
