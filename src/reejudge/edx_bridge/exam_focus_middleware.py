from __future__ import annotations

import html
import logging
import re
from collections.abc import Callable, Sequence
from urllib.parse import quote, unquote

from django.http import HttpRequest, HttpResponse, JsonResponse

from reejudge.core.contest_registry import get_contest_context_resolver
from reejudge.core.errors.exception_handler import build_error_payload
from reejudge.core.host_registry import get_course_access_adapter
from reejudge.core.interfaces.access_interface import CourseAccessPort
from reejudge.core.interfaces.contest_context_interface import (
    ActiveExamSessionDTO,
    ContestContextResolverPort,
)
from reejudge.edx_bridge.subsection_sync_store import OpenEdxSubsectionSyncStore

logger = logging.getLogger(__name__)

_SEQUENCE_API_RE = re.compile(r"^/api/courseware/sequence/([^/?]+?)/?$")
_XBLOCK_RE = re.compile(r"^/xblock/([^/?]+?)(?:/handler/.*|/)?$")
_COURSE_XBLOCK_RE = re.compile(r"^/courses/[^/]+/xblock/([^/?]+?)(?:/handler/.*|/)?$")
_COURSE_JUMP_TO_RE = re.compile(r"^/courses/[^/]+/jump_to/([^/?]+?)/?$")
_LEGACY_COURSEWARE_RE = re.compile(r"^/courses/([^/]+)/courseware(?:/.*)?$")


def extract_courseware_target(path: str) -> tuple[str, str] | None:
    """Return (kind, decoded_target) for Open edX courseware paths, or None if unrelated."""
    m = _SEQUENCE_API_RE.match(path)
    if m is not None:
        return ("sequence", unquote(m.group(1)))

    for pattern in (_XBLOCK_RE, _COURSE_XBLOCK_RE, _COURSE_JUMP_TO_RE):
        m = pattern.match(path)
        if m is not None:
            return ("xblock", unquote(m.group(1)))

    m = _LEGACY_COURSEWARE_RE.match(path)
    if m is not None:
        return ("courseware", unquote(m.group(1)))

    return None


def _wants_json_response(request: HttpRequest, kind: str) -> bool:
    if kind == "sequence" or request.path.startswith("/api/"):
        return True
    accept = str(request.headers.get("Accept", "") or "")
    return "application/json" in accept and "text/html" not in accept


def _build_return_url(session: ActiveExamSessionDTO) -> str:
    encoded_course = quote(session.course_id, safe="")
    if session.bound_subsection_usage_key:
        encoded_sub = quote(session.bound_subsection_usage_key, safe="")
        return f"/courses/{encoded_course}/jump_to/{encoded_sub}"
    return f"/oj/courses/{encoded_course}/contests/{session.contest_id}"


def _render_locked_html(session: ActiveExamSessionDTO) -> str:
    title = html.escape(session.contest_title)
    ends_iso = html.escape(session.ends_at.isoformat())
    return_url = html.escape(_build_return_url(session))
    contest_url = html.escape(
        f"/oj/courses/{quote(session.course_id, safe='')}/contests/{session.contest_id}"
    )
    return (
        "<!DOCTYPE html>"
        '<html lang="en"><head><meta charset="utf-8">'
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>Exam Focus Mode Active</title>"
        "<style>"
        "body{margin:0;padding:24px;font-family:system-ui,-apple-system,sans-serif;"
        "background:#f8fafc;color:#0f172a;display:flex;justify-content:center;}"
        ".card{max-width:560px;width:100%;background:#fff;border:1px solid #fed7aa;"
        "border-radius:12px;padding:24px;box-shadow:0 4px 16px rgba(15,23,42,.06);}"
        ".badge{display:inline-block;background:#fff7ed;color:#c2410c;border:1px solid #fdba74;"
        "border-radius:999px;font-size:12px;font-weight:600;padding:4px 10px;margin-bottom:12px;}"
        "h2{margin:0 0 8px;font-size:20px;}"
        "p{margin:0 0 12px;line-height:1.5;color:#334155;font-size:14px;}"
        ".actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px;}"
        ".btn{display:inline-block;padding:9px 16px;border-radius:8px;text-decoration:none;"
        "font-weight:600;font-size:14px;}"
        ".btn-primary{background:#0f172a;color:#fff;}"
        ".btn-secondary{background:#f1f5f9;color:#0f172a;border:1px solid #cbd5e1;}"
        "</style></head><body><div class=\"card\">"
        '<span class="badge">Exam Focus Mode Active (409)</span>'
        f"<h2>Other course materials are temporarily locked</h2>"
        f"<p>You are currently in an active isolated exam session: "
        f"<strong>{title}</strong>.</p>"
        f"<p>Access to all other course units, readings, videos, and previous submissions "
        f"is paused until <code>{ends_iso}</code> (or until you finish your exam).</p>"
        '<div class="actions">'
        f'<a class="btn btn-primary" href="{return_url}" target="_top">Return to Exam</a>'
        f'<a class="btn btn-secondary" href="{contest_url}" target="_top">Open Exam Contest</a>'
        "</div></div></body></html>"
    )


class ExamFocusMiddleware:
    """Per-user Open edX courseware guard blocking non-exam units with HTTP 409."""

    def __init__(
        self,
        get_response: Callable[[HttpRequest], HttpResponse],
        *,
        resolver_provider: Callable[[], ContestContextResolverPort | None] | None = None,
        access_port: CourseAccessPort | None = None,
        allowed_keys_provider: (
            Callable[[str | None, Sequence[str]], frozenset[str]] | None
        ) = None,
    ) -> None:
        self._get_response = get_response
        self._resolver_provider = resolver_provider or get_contest_context_resolver
        self._access_port: CourseAccessPort | None = access_port
        self._allowed_keys_provider = allowed_keys_provider

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.method == "OPTIONS":
            return self._get_response(request)

        target = extract_courseware_target(request.path)
        if target is None:
            return self._get_response(request)

        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return self._get_response(request)
        if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
            return self._get_response(request)

        user_id = getattr(user, "id", None)
        if user_id is None:
            return self._get_response(request)

        try:
            blocked = self._check_courseware_access(request, int(user_id), target)
            if blocked is not None:
                return blocked
        except Exception:
            logger.warning(
                "ExamFocusMiddleware failed open on path %s",
                request.path,
                exc_info=True,
            )
        return self._get_response(request)

    def _check_courseware_access(
        self,
        request: HttpRequest,
        user_id: int,
        target: tuple[str, str],
    ) -> HttpResponse | None:
        resolver = self._resolver_provider()
        if resolver is None:
            return None

        kind, target_key = target
        session = resolver.get_active_exam_session(user_id)
        if session is None and kind == "sequence":
            activate_sub = getattr(resolver, "activate_exam_session_for_subsection", None)
            if callable(activate_sub):
                session = activate_sub(user_id, target_key)
                if session is not None:
                    return None
        if session is None:
            return None

        access_port = self._access_port or get_course_access_adapter()
        if access_port.is_course_staff(request.user, session.course_id):
            return None

        allowed_keys = self._resolve_allowed_keys(session)
        if kind in ("sequence", "xblock") and target_key in allowed_keys:
            return None

        details: dict[str, object] = {
            "contest_id": session.contest_id,
            "contest_title": session.contest_title,
            "course_id": session.course_id,
            "bound_subsection_usage_key": session.bound_subsection_usage_key,
            "allowed_problem_ids": sorted(session.allowed_problem_ids),
            "started_at": session.started_at.isoformat(),
            "ends_at": session.ends_at.isoformat(),
            "return_url": _build_return_url(session),
        }
        if _wants_json_response(request, kind):
            payload = build_error_payload(
                code="EXAM_SESSION_LOCKED",
                message=(
                    "You have an active exam session; other course materials and units "
                    "are temporarily locked until your exam ends."
                ),
                details=details,
            )
            return JsonResponse(payload, status=409)

        return HttpResponse(
            _render_locked_html(session),
            status=409,
            content_type="text/html; charset=utf-8",
        )

    def _resolve_allowed_keys(self, session: ActiveExamSessionDTO) -> frozenset[str]:
        if self._allowed_keys_provider is not None:
            return self._allowed_keys_provider(
                session.bound_subsection_usage_key,
                tuple(session.allowed_problem_usage_keys),
            )
        return OpenEdxSubsectionSyncStore().collect_allowed_usage_keys(
            session.bound_subsection_usage_key,
            tuple(session.allowed_problem_usage_keys),
        )
